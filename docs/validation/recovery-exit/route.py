"""Post hoc comparison using only the previously defined entry selector.

Reuse a whole observed run, never a partial execution or a new budget.
Timing is kinematic distance/speed, not a simulation clock.
"""

import argparse
import json
import statistics
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from exercise import HERE, check, lab, read
from score_exit import AUTHORS, SEEDS, classify


def load(root, report, cases, name):
    path = root / (name + ".jsonl")
    check(lab.sha(path), report["versions"][name]["runs"], name)
    rows = {}
    with path.open() as stream:
        for line in stream:
            row = json.loads(line)
            key = (row["seed"], row["id"])
            case = cases[key]
            check(key in rows, False, "distinct jobs")
            check(row["cohort"], case["cohort"], "cohort")
            rows[key] = row
    check(rows.keys(), cases.keys(), "complete batch")
    return rows


def travel(keys, rows):
    durations = []
    speeds = Counter()
    legs = Counter()
    for key in keys:
        if not rows[key]["detail"]["new_delivery"]:
            continue
        moves = [
            step
            for step in rows[key]["live"]["result"]["steps"]
            if step["action"]["op"] == "carry"
        ]
        legs[str(len(moves))] += 1
        speeds.update(str(m["action"]["speed"]) for m in moves)
        durations.append(
            sum(abs(m["after"]["x"] - m["before"]["x"]) / m["action"]["speed"] for m in moves)
        )
    return dict(
        n=len(durations),
        legs=legs,
        speeds_mm_s=speeds,
        nominal_seconds=[round(f(durations), 3) for f in (min, statistics.median, max)],
    )


def compare(root):
    report = read(HERE / "results.json")
    check(lab.sha(root / "cases.json"), report["cases"], "same starting points")
    cases = {
        (int(seed), key): case
        for seed, batch in read(root / "cases.json").items()
        for key, case in batch.items()
    }
    # The old control and a candidate both saw precisely the same starting conditions.
    # Only a previous transport drop can select the checked historical branch.
    old = load(root, report, cases, "p_legacy")
    p = load(root, report, cases, "p")
    chosen = set()
    for k, case in cases.items():
        history = case["context"]["history"]
        pick = bool(
            history
            and history[-1]["action"]["op"] == "carry"
            and history[-1]["result"]["status"] == "dropped"
        )
        check(pick, old[k]["use_old"], "old entry decision")
        if pick:
            chosen.add(k)
        else:
            check(p[k], old[k], "unchanged P outside historical branch")
    failures = [k for k, c in cases.items() if c["cohort"] == "regressed_71"]
    check(
        (len(failures), chosen.intersection(failures)),
        (142, set()),
        "disjoint from original failures",
    )
    shared = {k for k in failures if p[k]["detail"]["delivered"]}
    answer = {}
    for name in AUTHORS:
        rows = load(root, report, cases, name)
        shared.intersection_update(k for k in failures if rows[k]["detail"]["delivered"])
    for name in ("p", *AUTHORS):
        rows = p if name == "p" else load(root, report, cases, name)
        out = dict(
            recovered=travel(failures, rows),
            same_jobs=travel(sorted(shared), rows),
            same_ids=[list(k) for k in sorted(shared)],
        )
        for group, original in (("original", True), ("fresh", False)):
            counts = Counter()
            for k, c in cases.items():
                if (k[0] in SEEDS) != original:
                    continue
                base = rows[k]["detail"]["delivered"]
                ref = p[k]["detail"]["delivered"]
                selected = old[k] if k in chosen else rows[k]
                verdict = classify(c, selected)
                ok = verdict["delivered"]
                counts.update(
                    n=1,
                    historical=k in chosen,
                    delivered=ok,
                    confirmed=verdict["confirmed"],
                    confirmed_by_historical=k in chosen and verdict["confirmed"],
                    retained_16=c["cohort"] == "retained_16" and ok,
                    held=verdict["held"],
                    misplaced=verdict["misplaced"],
                    dropped=verdict["dropped"],
                    slipped=verdict["slipped"],
                    added=ok and not base,
                    lost=base and not ok,
                    gained_vs_p=ok and not ref,
                    lost_vs_p=ref and not ok,
                )
            out[group] = counts
        answer[name] = out
    return answer


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--export", type=Path)
    args = parser.parse_args()
    result = compare(args.directory)
    if args.export:
        lab.write(args.export, result)
    else:
        check(result, read(HERE / "routes.json"), "entry selector and travel estimates")
        print("Whole-run entry selection and nominal transport duration agree.")
