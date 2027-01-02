"""Check the archived Hypothesis 1 comparison without a simulator or device."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import subprocess


TABLE = Path(__file__).resolve().parents[2] / "docs/validation/rehearsal/hypothesis.csv"
DIGEST = "a8e1d423c3a7f6cc439bec995aa7618ba081fe76b03bdb0d2413bdfe72015583"
ROSTER = "13fc0fec84e1ea25f3b042e3d0380793fa3220ea8a47b8eeac43bd8aaea77371"
ARMS = dict(B="baseline", N="candidate", R="revised")
TRUTH = {"True": "p", "False": "f"}
ONLINE = {"success": "p", "failure": "f", "unknown": "u"}
# Physical pass B/N/R, B or N. Repeat for joint online confirmation.
EXPECTED = {
    "original": (4, 5, 5, 5, 3, 4, 4, 4),
    "previous": (8, 24, 26, 26, 6, 19, 20, 20),
    "old": (12, 29, 31, 31, 9, 23, 24, 24),
    "new": (57, 82, 87, 85, 42, 60, 63, 62),
    "old_pair": (2, 0, 2, 2, 1, 0, 1, 1),
    "h": (19, 29, 29, 29, 14, 21, 21, 21),
    "u": (19, 24, 29, 27, 14, 18, 21, 20),
    "d": (19, 29, 29, 29, 14, 21, 21, 21),
}


def check(condition, problem):
    if not condition:
        raise ValueError(problem)


def load(archive):
    check(hashlib.sha256(TABLE.read_bytes()).hexdigest() == DIGEST, "unexpected table")
    with TABLE.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    starts = {}
    for row in rows:
        arm, label = row["version"], row["label"]
        group = starts.setdefault(label, {})
        check(arm not in group, (label, arm))
        group[arm] = row
        truth, verdict = TRUTH[row["passed"]], ONLINE[row["outcome"]]
        check(verdict in ("u", truth), (label, "false decision"))
        check((row["phase"] == "closed") == (label != "limits-4"), (label, "exit"))
    check(len(starts) == 133, "incomplete roster")
    for label, group in starts.items():
        check(group.keys() == ARMS.keys(), label)
        for key in ("group", "matched", "dt_ns", "camera"):
            check(len({row[key] for row in group.values()}) == 1, (label, key))
    if archive:
        # Repeated runs acquire new IDs and have different wall-clock timings.
        seen = set()
        for arm, folder in ARMS.items():
            with (archive / folder / "private/runs.csv").open(encoding="utf-8", newline="") as f:
                originals = list(csv.DictReader(f))
            check([r["label"] for r in originals] == list(starts), folder)
            roster = []
            for r in originals:
                run = r["run"]
                check(len(run) == 32 and all(c in "0123456789abcdef" for c in run), folder)
                check(run not in seen, (folder, "duplicate run"))
                seen.add(run)
                raw = archive / folder / "private" / f"{run}.json"
                setup = json.loads(raw.read_bytes())["setup"]
                check(setup["run"] == run, (folder, r["label"], "setup"))
                roster.append(dict(label=r["label"], group=r["group"], matched=r["matched"] or None,
                                   fixture=setup["fixture"], instruments=setup["instruments"]))
                for key, value in starts[r["label"]][arm].items():
                    if key != "version":
                        check(r[key] == value, (folder, r["label"], key))
            frozen = json.dumps(roster, sort_keys=True, separators=(",", ":"), allow_nan=False)
            check(hashlib.sha256(frozen.encode()).hexdigest() == ROSTER, (folder, "roster"))
    return starts


def check_steps(starts, labels):
    for missing, count, expected in [(False, 24, [14, 18, 21]), (True, 8, [5, 6, 8])]:
        grouped = {}
        for label in labels:
            row = starts[label]["B"]
            if bool(row["matched"]) != missing:
                continue
            base, step = label.rsplit("-", 1)
            check(int(row["dt_ns"]) == {"h": 500000, "u": 1000000, "d": 2000000}[step], label)
            if missing:
                check(row["matched"] == label.removeprefix("missing-"), label)
                check(row["matched"] in labels, label)
            grouped.setdefault(base, set()).add(label)
        check(len(grouped) == count and all(len(v) == 3 for v in grouped.values()), "steps")
        # Choose the version before checking all steps for each physical start.
        stable = [{base for base, names in grouped.items()
                   if all(starts[n][arm]["passed"] == "True" for n in names)} for arm in ARMS]
        check([len(s) for s in stable] == expected, ("fixed version", stable))
        check(stable[0] | stable[1] <= stable[2], "lost a three-step pass")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reader")
    parser.add_argument("--archive", type=Path, help="optional root containing all three arms")
    args = parser.parse_args()
    starts = load(args.archive)
    old, new = list(starts)[:37], list(starts)[37:]
    check_steps(starts, new)
    splits = dict(original=old[:7], previous=old[7:], old=old, new=new,
                  old_pair=["near-3", "absent-1"])
    splits.update({s: [n for n in new if n.endswith("-" + s)] for s in "hud"})

    def pair(n, a):
        row = starts[n][a]
        return TRUTH[row["passed"]] + ONLINE[row["outcome"]]

    queries, expected = [], []
    for name, labels in splits.items():
        passed, confirmed = {}, {}
        for arm in ARMS:
            passed[arm] = {n for n in labels if starts[n][arm]["passed"] == "True"}
            confirmed[arm] = {n for n in passed[arm] if starts[n][arm]["outcome"] == "success"}
        counts = tuple(len(x) for data in (passed, confirmed)
                       for x in (*data.values(), data["B"] | data["N"]))
        check(counts == EXPECTED[name], (name, counts))
        for arms in ("BN", "BR", "NR", "BNR"):
            queries.append("L " + " ".join("".join(pair(n, a) for a in arms) for n in labels))
            values = []
            for data in (passed, confirmed):
                prior = set.union(*(data[a] for a in arms[:-1]))
                current = data[arms[-1]]
                if arms.endswith("R"):
                    check(prior <= current, (name, arms, prior - current))
                values.extend([len(prior), len(current), len(current - prior), len(prior - current), 0])
            expected.append(" ".join(map(str, values)))
    result = subprocess.run([args.reader], input="\n".join(queries) + "\n", text=True,
                            stdout=subprocess.PIPE, check=True, timeout=30)
    lines = result.stdout.splitlines()
    check(len(lines) == len(expected), "missing comparison")
    for i, (got, want) in enumerate(zip(lines, expected), 1):
        check(got == want, (i, got, want))
    print(f"Rail models: 133 starts × 3 versions, {len(lines)} history comparisons")


if __name__ == "__main__":
    main()
