"""Check the frozen rail comparison. Optional local originals never enter Git."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import subprocess

TABLE = Path(__file__).resolve().parents[2] / "docs/validation/rehearsal/model-revision.csv"
ARMS = ("baseline", "masked", "candidate")
CHANNELS = ("station", "tool_rate", "load_rate")
GRADES = {"True": "p", "False": "f", "success": "p", "failure": "f", "unknown": "u"}
METRICS = ("decisions", "access", "answered", "path")
DETAILS = ("samples", "writes", "resumes", "duration_ns", "phase", "cause", "selection")
# The first eight cells use 4*B+2*M+N. Then B→N, B→M, M→N, each arm's
# truth × verdict, and the number of starts without an opportunity.
EXPECTED = (
    [3, 1, 0, 0, 0, 2, 0, 1,  1, 0, 1, 0, 0,  0, 3, 0, 2, 0,  4, 0, 3, 0, 0,
     3, 0, 1, 0, 2, 1, 0, 0, 0,  1, 0, 0, 0, 2, 4, 0, 0, 0,  4, 0, 1, 0, 2, 0, 0, 0, 0,  3],
    [10, 14, 0, 0, 1, 3, 0, 2,  18, 2, 14, 1, 0,  0, 6, 0, 4, 0,  22, 0, 17, 0, 0,
     6, 0, 2, 0, 4, 18, 0, 0, 0,  2, 0, 0, 0, 4, 24, 0, 0, 0,  19, 0, 5, 0, 4, 2, 0, 0, 0,  6],
)


def require(ok, item):
    if not ok:
        raise ValueError(item)


def token(value):
    return "_" if value is None else str(value)


def project_window(data, masked):
    """Reconstruct one question from released frames, excluding the initial frame."""
    record = data["record"]
    asks = [a["event"] for a, b in record["events"] if a["event"]["op"] == "ask" and b["result"]["ok"]]
    channels = tuple(c["name"] for c in data["contract"]["channels"])
    require(channels == ("encoder", *CHANNELS), channels)
    period = int(data["contract"]["period_ns"])
    for d, log, ask in zip(record["decisions"], record["advice_reads"], asks, strict=True):
        n = d["prefix_steps"]
        cut = n * period
        require(int(ask["at_ns"]) <= cut < int(ask["until_ns"]), ask)
        frames = []
        for i, f in enumerate(data["samples"][1:n+1], 1):
            require(f["seq"] == i+1 and int(f["sampled_ns"]) == i*period, f)
            values = ":".join(map(token, f["values"][1:]))
            frames.append(f"{i+1}:{i*period}:{i*period}:{values}")
        # A retrospective bound of one full pass. The original experiment
        # counted each call but did not install this new Rust window.
        ops = ["W", "mask" if masked else "live", str(n*3), str(cut), ask["until_ns"],
               "2", str(n+1), ",".join(CHANNELS), ",".join(frames)]
        answers = ["ok"]
        for q in log:
            require(q["seq"] == q["tick"]+1 and q["sampled_ns"] == q["tick"]*period
                    and q["at_ns"] == cut, q)
            ops.append(f"{cut}:{q['name']}:{q['seq']}")
            answers.append(token(q["value"]))
        ops.append(str(cut))
        delivered = sum(q["value"] is not None for q in log)
        answers.append(f"end:{len(log)}:{delivered}")
        yield " ".join(ops), " ".join(answers)


def originals(folder, checks):
    """Compare the existing record format with the small public table."""
    batches = []
    for arm in ARMS:
        with (folder / arm / "private/runs.csv").open(newline="") as stream:
            batches.append(list(csv.DictReader(stream)))
    used = set()
    for trio in zip(*batches, strict=True):
        paths, prefixes, first_reads = [], [], []
        for arm, row in zip(ARMS, trio, strict=True):
            run = row["run"]
            require(run.isalnum() and run not in used, run)
            used.add(run)
            data = json.loads((folder / arm / "public" / f"{run}.json").read_text())
            require(data["contract"]["run"] == run, run)
            rec = data["record"]
            calls = rec["decisions"]
            n = calls[0]["prefix_steps"] if calls else None
            prefixes.append((n, rec["planning"], data["samples"][:n+1] if calls else None,
                             rec["path"][:n] if calls else None))
            paths.append((data["samples"], rec["path"], rec["result"], rec["events"]))
            # Remove only the independent run label before testing equality.
            for call, reply in rec["events"]:
                require(call.pop("run") == reply.pop("run") == run, run)
            queries = [q for log in rec.get("advice_reads", []) for q in log]
            require(len(calls) == int(row["decisions"]) and len(queries) == int(row["access"])
                    and sum(q["value"] is not None for q in queries) == int(row["answered"])
                    and rec["result"]["outcome"] == row["outcome"], run)
            if arm != "baseline":
                checks.extend(project_window(data, arm == "masked"))
                # In this frozen cohort every first read returns zero in N.
                if calls:
                    first = queries[0]
                    require(first["value"] == (None if arm == "masked" else 0), run)
                    first_reads.append({k: v for k, v in first.items() if k != "value"})
            yield {"label": row["label"], "matched": row["matched"], "arm": arm,
                   "grades": GRADES[row["passed"]] + GRADES[row["outcome"]],
                   **{k: row[k] for k in METRICS[:-1]}, "path": str(paths.index(paths[-1])),
                   **{k: row[k] for k in DETAILS}}
        require(prefixes[0] == prefixes[1] == prefixes[2], trio[0]["label"])
        require(not first_reads or first_reads[0] == first_reads[1], trio[0]["label"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reader")
    parser.add_argument("--archive", type=Path, help="optional original three-run experiment directory")
    args = parser.parse_args()
    checks = []
    with TABLE.open(newline="") as file:
        rows = list(csv.DictReader(file))
    if args.archive:
        require(rows == list(originals(args.archive, checks)), "archive projection changed")
        require(len(checks) == 56, "missing history")
    lines = []
    for i in range(0, len(rows), 3):
        group = rows[i:i+3]
        require([r["arm"] for r in group] == list(ARMS), i)
        require(len({(r["label"], r["matched"]) for r in group}) == 1, i)
        grades = "".join(r["grades"] for r in group)
        lines.append(":".join([grades] + [r[k] for r in group for k in METRICS]))
    require(len(lines) == 37 and hashlib.sha256(TABLE.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            == "aa8b72dfd3e228f33ac3a473cf20ed45da3733d82b8c88824a96c144d89f734d", "check frozen starts and per-run evidence")
    for cohort, expected in zip((lines[:7], lines[7:]), EXPECTED, strict=True):
        checks.append(("R " + " ".join(cohort), " ".join(map(str, expected))))
    reply = subprocess.run([args.reader], input="".join(s+"\n" for s, _ in checks),
                           text=True, capture_output=True, check=True, timeout=30)
    for i, ((_, expected), line) in enumerate(zip(checks, reply.stdout.splitlines(), strict=True), 1):
        require(expected == line, f"reply {i}: expected {expected}, got {line}")
    print(f"Matched 7 regression and 30 held-out triples, {len(checks)-2} archived windows")


if __name__ == "__main__":
    main()
