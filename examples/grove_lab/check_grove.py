"""Read the archived blind run. Neither candidate gets the simulator's private k."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

from world import COUNTS, GROUPS, digest, encode

ROOT = Path(__file__).resolve().parents[2]
# The independent run is fixed. Revisions or new inputs require a separate record.
AUDIT = "94f55cb71716f2ebb09223a06dedec90d9d659d93f7e2fb2ecd60fb1b8d5ba68"


def stream(args, packets):
    raw = b"".join(encode(x) + b"\n" for x in packets)
    proc = subprocess.run(args, input=raw, stdout=subprocess.PIPE, check=True, timeout=60)
    lines = proc.stdout.splitlines()
    if len(lines) != len(packets):
        raise ValueError("unexpected response count")
    return [json.loads(line) for line in lines]


def table(group, sample, projection, goal):
    # This is a retrospective question about the projection, including 'hold'.
    # Scope covers the archived sample and does not authorize a candidate to run.
    rows = []
    for x in sample:
        seen = digest(x["observation"])
        key = seen if projection == "full" else x["states"][projection]
        times = x["times"]
        if goal == "first":
            ok = [i == times.index(min(times)) for i in range(3)]
        elif goal == "tie":
            ok = [t == min(times) for t in times]
        else:
            ok = [t <= int(goal.removeprefix("by.")) for t in times]
        grades = ["pass" if b else "fail" for b in ok]
        if x["replay"][goal] != grades:
            raise ValueError(f"grade mismatch for {group} {goal} {seen}")
        rows.append([seen, key, grades])
    basis = dict(task=goal, phase="route", domain=group, model=projection,
                 epoch=digest([AUDIT, group, projection, goal]), plans=list("ABC"))
    return dict(abstraction="1", basis=basis, current=basis, scope="pass", rows=rows)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("audit", type=Path)
    p.add_argument("examples", type=Path, help="Cargo target/release/examples directory")
    args = p.parse_args()
    raw = args.audit.read_bytes()
    if sha256(raw).hexdigest() != AUDIT:
        raise ValueError("not the archived observation, projection and outcome table")
    cases = [json.loads(line) for line in raw.splitlines()]
    if Counter(x["group"] for x in cases) != {g: COUNTS[g] for g in GROUPS}:
        raise ValueError("incomplete groups")
    inputs = [dict(observation=x["observation"], k=x["k"]) for x in cases]
    replay = stream([args.examples / "depot", "--grades"], inputs)
    for i, (x, result) in enumerate(zip(cases, replay, strict=True)):
        if result is None or encode(x["times"]) != encode(result["times"]):
            raise ValueError(f"private replay differs at {i}")
        x["replay"] = result

    packets = [table(group, [x for x in cases if x["group"] == group], projection, goal)
               for group in GROUPS for projection in ("full", "old", "v1", "v2")
               for goal in ("first", "tie", "by.8", "by.18")]
    official = stream([args.examples / "abstraction"], packets)
    independent = stream([sys.executable, "-B", ROOT / "protocol/checks/test_abstraction.py", "--stdin"], packets)
    counts = {}
    for packet, rust, py in zip(packets, official, independent, strict=True):
        b = packet["basis"]
        if encode(rust) != encode(py) or rust["state"] != "reviewed":
            raise ValueError(f"review differs for {b}")
        groups = rust["groups"]
        if sum(g["count"] for g in groups) != len(packet["rows"]):
            raise ValueError(f"incomplete output for {b}")
        by_goal = counts.setdefault(b["domain"], {}).setdefault(b["model"], {})
        by_goal[b["task"]] = dict(Counter(g["kind"] for g in groups))
    result = dict(audit=AUDIT, trials=len(cases), branches=3*len(cases), tables=len(packets), groups=counts)
    print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
