#!/usr/bin/env python3
"""Compare protocol/examples/learning/coverage.md with paired nominal decisions in trial.py's raw archive."""
import argparse
import csv
import json
import subprocess
from collections import Counter
from pathlib import Path

POLICIES = ("task", "other")
GRADE = {"hit": "pass", "excluded": "pass", "unknown": "unknown"}


def load(raw):
    with (raw / "groups.jsonl").open() as f:
        records = list(map(json.loads, f))
    groups = {r["group"]: r for r in records}
    public = {(r["R"], r["d"], r["prior"], r["col"]) for r in records}
    if len(records) != 324 or len(public) != 324 or groups.keys() != set(range(324)):
        raise ValueError("expected 324 distinct public groups")
    pairs = {g: [{} for _ in r["points"]] for g, r in groups.items()}
    unique = {(g, x, z) for g, r in groups.items() for x, z in r["points"]}
    if len(unique) != 1404 or sum(map(len, pairs.values())) != 1404 or not all(pairs.values()):
        raise ValueError("expected 1,404 distinct positions across nonempty groups")
    views = {}
    with (raw / "trials.csv").open(newline="") as f:
        for r in csv.DictReader(f):
            p = r["policy"]
            if r["bias"] != "0" or p not in POLICIES:
                continue
            g, i = int(r["group"]), int(r["row"])
            if not 0 <= i < len(pairs[g]) or p in pairs[g][i]:
                raise ValueError(("invalid or repeated row", g, i, p))
            if groups[g]["points"][i] != [int(r["x"]), int(r["z"])]:
                raise ValueError(("position mismatch", g, i, p))
            allowed = ("", "0", "1") if p == "task" else ("", "0")
            if r["view"] not in allowed or views.setdefault((g, p), r["view"]) != r["view"]:
                raise ValueError(("invalid or inconsistent view", g, p))
            pairs[g][i][p] = r["outcome"]
    for g, rows in pairs.items():
        for i, row in enumerate(rows):
            if row.keys() != set(POLICIES) or any(v not in GRADE for v in row.values()):
                raise ValueError(("incomplete or unexpected nominal pair", g, i, row))
    return pairs


def compare(pairs, solver):
    # Both programs are available in this static comparison. Always keep task.
    requests = []
    for g in sorted(pairs):
        rows = [[GRADE[r[p]] for p in POLICIES] for r in pairs[g]]
        requests.append(dict(current=0, checks=[["pass", "pass"]], retain=[True, False], rows=rows))
    data = "".join(json.dumps(r) + "\n" for r in requests)
    output = subprocess.run([solver.resolve(), "--coverage"], input=data, text=True,
                            stdout=subprocess.PIPE, check=True)
    totals, split = Counter(), []
    for g, line in zip(sorted(pairs), output.stdout.splitlines(), strict=True):
        rows = pairs[g]
        n = len(rows)
        task, other = ({i for i, r in enumerate(rows) if r[p] in ("hit", "excluded")}
                       for p in POLICIES)
        selected = ["pass" if i in task else "unknown" for i in range(n)]
        best = max(len(task), len(other))
        full = dict(covered=sorted(task | other), best=best, selected=selected)
        kept = dict(covered=sorted(task), best=len(task), selected=selected)
        expected = dict(full=dict(choice=0, score=full), retained=dict(choice=0, score=kept))
        if json.dumps(json.loads(line), sort_keys=True) != json.dumps(expected, sort_keys=True):
            raise ValueError(("coverage mismatch", g, expected, line))
        totals.update(groups=1, cases=n, task=len(task), other=len(other),
                      task_only=len(task - other), other_only=len(other - task),
                      both=len(task & other), neither=n - len(task | other),
                      covered=len(task | other), best=best,
                      retained_covered=len(task), retained_best=len(task),
                      task_full_groups=len(task) == n, other_full_groups=len(other) == n,
                      both_full_groups=len(task & other) == n, best_full_groups=best == n,
                      union_full_groups=len(task | other) == n)
        if task - other and other - task:
            split.append(g)
        if g == 160:
            example = dict(rows=rows, covered=full["covered"], best=best,
                           retained_covered=kept["covered"])
    outcomes = {p: Counter(r[p] for rows in pairs.values() for r in rows) for p in POLICIES}
    return dict(totals=totals, outcomes=outcomes, bidirectional_groups=split, group_160=example)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("raw", type=Path)
    parser.add_argument("solver", type=Path)
    args = parser.parse_args()
    print(json.dumps(compare(load(args.raw), args.solver), indent=2, sort_keys=True))
