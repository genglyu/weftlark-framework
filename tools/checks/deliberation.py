"""Audit the published order, prior results and paired requests without a simulator."""
import argparse
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import subprocess


BASE = Path(__file__).resolve().parents[2] / "docs/validation/rehearsal"
TABLE = BASE / "deliberation.csv"
DIGEST = "b5517ba8e66f6924c63197ed173c2ea024fcd3cca19e3e592c6f8f4d99c17152"
ROSTER = "bcd30575f6db295336c3facabd14cf9276cec48aa64c98cec2d647c573c35cc7"
ARMS = {"R": "revised", "S": "candidate", "A": "ablated"}
FIELDS = ("label group matched dt_ns camera samples writes requests decisions resumes selection "
          "outcome phase cause passed duration_ns access answered").split()
EXTRA = "tracking optional local local_reads changes early".split()
TRUTH = {"True": "p", "False": "f"}
ONLINE = {"success": "p", "failure": "f", "unknown": "u"}
EXIT = {"closed": "p", "retiring": "u"}


def check(ok, problem):
    if not ok:
        raise ValueError(problem)


def read(path):
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def prefix(record, states, applied):
    """Bind through the first proposal, before any effects of suppressing it."""
    local = record["local"]
    for index, item in enumerate(local):
        if item["proposed"]["action"] == "ask":
            tick = item["tick"]
            check(item["applied"] == applied and 0 <= tick <= len(record["path"]), tick)
            return (record["start"], record["path"][:tick], states[:tick + 1],
                    local[:index], {k: v for k, v in item.items() if k != "applied"})
    raise ValueError("missing optional proposal")


def extract(root):
    """Read only the specified archives. Never send private state to the adviser."""
    seen, output, paired, prefixes = set(), [], {}, {}
    for arm, folder in ARMS.items():
        batch = root / folder
        roster = []
        for row in read(batch / "private/runs.csv"):
            label, run = row["label"], row["run"]
            check(len(run) == 32 and all(c in "0123456789abcdef" for c in run), folder)
            check(run not in seen, (arm, label, "duplicate run"))
            seen.add(run)
            private = json.loads((batch / "private" / (run + ".json")).read_bytes())
            public = json.loads((batch / "public" / (run + ".json")).read_bytes())
            setup, record = private["setup"], public["record"]
            check(setup["run"] == public["contract"]["run"] == run, (label, "identity"))
            check(str(private["truth"]["passed"]) == row["passed"]
                  and all(record["result"][k] == row[k] for k in ("outcome", "phase", "cause"))
                  and len(private["states"]) == 1 + len(record["path"]), (label, "results"))
            origin = dict(label=label, group=row["group"], matched=row["matched"] or None,
                          fixture=setup["fixture"], instruments=setup["instruments"])
            roster.append(origin)
            check(str(origin["fixture"]["dt_ns"]) == row["dt_ns"]
                  and str(origin["instruments"]["camera"]) == row["camera"], label)
            if arm == "A":
                check(origin == paired[label], (label, "different condition"))
                check(prefix(record, private["states"], "keep") == prefixes[label],
                      (label, "different prefix"))
            reasons = Counter(p["event"]["reason"] for p, _ in record["events"]
                              if p["event"]["op"] == "ask")
            local = record.get("local", [])
            actions = Counter(item["applied"] for item in local)
            check(sum(reasons.values()) == int(row["requests"])
                  and reasons["local_request"] == actions["ask"], (arm, label, "requests"))
            if arm == "S" and actions["ask"]:
                paired[label] = origin
                prefixes[label] = prefix(record, private["states"], "ask")
            extra = (reasons["tracking_lag"], actions["ask"], len(local),
                     sum(len(item["reads"]) for item in local),
                     sum(item["applied"] not in ("keep", "ask", "finish", item["program"])
                         for item in local), actions["finish"])
            output.append({"arm": arm, **{k: row[k] for k in FIELDS},
                           **dict(zip(EXTRA, map(str, extra)))})
        if arm == "A":
            check(roster == list(paired.values()), "missing or extra control")
        else:
            body = json.dumps(roster, sort_keys=True, separators=(",", ":"), allow_nan=False)
            check(hashlib.sha256(body.encode()).hexdigest() == ROSTER, (arm, "roster"))
    return output


def triple(row):
    return TRUTH[row["passed"]] + ONLINE[row["outcome"]] + EXIT[row["phase"]]


def impact(x, y):
    if "u" in (x, y):
        return "unknown"
    return {"pp": "both", "pf": "gain", "fp": "loss", "ff": "neither"}[x + y]


def grades(row):
    p, v, e = triple(row)
    return p, ("f" if "f" in (p, v) else "p" if p == v == "p" else "u"), e


def compare(rows, reader):
    groups = {}
    for row in rows:
        label, arm = row["label"], row["arm"]
        group = groups.setdefault(label, {})
        check(arm in ARMS and arm not in group, (label, arm))
        group[arm] = row
        check(int(row["requests"]) == int(row["tracking"]) + int(row["optional"]), label)
        check(arm == "S" or row["optional"] == "0", label)
        check(row["local"] == "0" or arm != "R", label)
    labels = list(groups)
    check(len(labels) == 229, "roster size")
    history = read(TABLE.with_name("hypothesis.csv"))
    previous = [r for r in history if r["version"] == "R"]
    check(labels[:133] == [r["label"] for r in previous], "old roster")
    for old in previous:
        check(all(old[k] == groups[old["label"]]["R"][k] for k in FIELDS), old["label"])
    for metric, name in enumerate(("physical", "confirmation", "exit")):
        old_pass = {r["label"] for r in history if grades(r)[metric] == "p"}
        lost = sorted(k for k in old_pass if grades(groups[k]["S"])[metric] != "p")
        print("B/N/R union", name, len(old_pass), "lost", lost)

    queries, expected = [], []
    for label, group in groups.items():
        s, a = group["S"], group.get("A")
        check((int(s["optional"]) > 0) == (a is not None), (label, "suppression"))
        for key in ("group", "camera", "matched", "dt_ns"):
            check(len({r[key] for r in group.values()}) == 1, (label, key))
        queries.append(f"A {s['optional']} {triple(s)} {triple(a) if a else '-'}")
        if a:
            expected.append(" ".join(impact(x, y) for x, y in zip(grades(s), grades(a))))
        else:
            expected.append("unasked unasked unasked")

    run = subprocess.run([reader], input="\n".join(queries) + "\n", text=True,
                         stdout=subprocess.PIPE, check=True, timeout=30)
    output = run.stdout.splitlines()
    check(len(output) == len(expected), "incomplete reader output")
    for label, got, want in zip(labels, output, expected):
        check(got == want, (label, got, want))
    for label_set in (labels[:37], labels[37:133], labels[133:]):
        pairs = [groups[k] for k in label_set]
        for metric, name in enumerate(("physical", "confirmation", "exit")):
            counts = Counter(grades(g["R"])[metric] + grades(g["S"])[metric] for g in pairs)
            print(len(pairs), name, "R→S", dict(sorted(counts.items())))
        print("optional intervention (physical / confirmation / exit)",
              dict(Counter(v for k, v in zip(labels, output) if k in label_set)))
        for arm in ARMS:
            runs = [g[arm] for g in pairs if arm in g]
            totals = {key: sum(int(r[key]) for r in runs)
                      for key in ("tracking", "optional", "writes", "local", "local_reads",
                                  "access", "duration_ns")}
            print(arm, len(runs), totals)
        questions = Counter()
        for g in pairs:
            if "A" in g:
                questions[impact(grades(g["S"])[0], grades(g["A"])[0])] += int(g["S"]["optional"])
        print("calls grouped by trial-level physical impact", dict(questions))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reader")
    parser.add_argument("--archive", type=Path, help="optional root containing original runs")
    args = parser.parse_args()
    check(hashlib.sha256(TABLE.read_bytes()).hexdigest() == DIGEST, "unexpected table")
    rows = read(TABLE)
    if args.archive:
        check(rows == extract(args.archive), "different archive")
    compare(rows, args.reader)


if __name__ == "__main__":
    main()
