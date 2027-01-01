"""Audit matched starts for the cost of entering custody.

This program checks archived decisions and derives an optimistic physical limit.
It never supplies hidden parameters to a policy. No new actions are run.
"""

import argparse
import json
import sys
from collections import Counter
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from exercise import HERE, check, lab, material, read
from score_exit import AUTHORS, RATES


def checked_lines(path, digest):
    check(lab.sha(path), digest, path.name)
    with path.open() as stream:
        for line in stream:
            yield json.loads(line)


def terminal_limit(case):
    """Best possible capacity at the nearest point within tolerance, before speed load."""
    world = case["world"]
    x = world["x"]
    goal = case["context"]["station"]
    distance = abs(goal - x) - 2
    check(distance > 0, True, "no start in goal")
    check(world["placed"] or world["held"] or world["lifted"], False, "initially supported")
    mu = Fraction(str(world["mu"]))
    rate = Fraction(str(world["decay"]))
    floor = Fraction(1, 100)
    best_mu = max(floor, mu - rate * distance)
    capacity = best_mu * world["limit"] * Fraction(str(world["stiffness"]))
    return distance, best_mu, capacity


def audit(root):
    d = read(HERE / "results.json")
    for key in ("cases", "challenges"):
        check(lab.sha(root / (key + ".json")), d[key], key)
    cases = read(root / "cases.json")
    pairs = read(root / "challenges.json")
    limits = {}
    for row in pairs:
        suite = row["suite"]
        if suite not in RATES:
            continue
        original = cases[str(row["seed"])][row["id"]]
        check(original["cohort"], "regressed_71", "reference")
        material.resolution.only_decay(original, row["case"], RATES[suite])
        limits[suite, row["seed"], row["id"]] = terminal_limit(row["case"])
    bound = {}
    for label in RATES:
        data = [m for key, m in limits.items() if key[0] == label]
        check(len(data), 142, "matched starts")
        bound[label] = dict(
            min_mm=min(m[0] for m in data),
            max_remaining_mu=float(max(m[1] for m in data)),
            max_capacity=float(max(m[2] for m in data)),
            physically_impossible=sum(m[2] <= Fraction(9, 2) for m in data),
        )
    check(bound["fast"]["physically_impossible"], 142, "fast-twin upper bound")
    outcomes = {}
    for name in ("p", "q", "r", *AUTHORS):
        version = d["versions"][name]
        originals = {
            (r["seed"], r["id"]): r
            for r in checked_lines(root / (name + ".jsonl"), version["runs"])
            if r["cohort"] == "regressed_71"
        }
        counts = {k: Counter() for k in RATES}
        for row in checked_lines(
            root / (name + "-challenges.jsonl"), version["challenges"]["runs"]
        ):
            label, key = row["suite"], (row["seed"], row["id"])
            if label not in counts:
                continue
            base = originals[key]
            if not base["detail"]["delivered"]:
                continue
            steps = base["live"]["result"]["steps"]
            first = next(i for i, t in enumerate(steps) if t["action"]["op"] == "carry")
            branch = row["live"]["result"]["steps"]
            check(
                branch[:first],
                steps[:first],
                "same actions, states and replies up to transport",
            )
            for k in ("before", "action"):
                check(branch[first][k], steps[first][k], "identical first transport")
            check(branch[first]["before"]["lifted"], True, "custody")
            detail = row["detail"]
            impossible = limits[(label,) + key][2] <= Fraction(9, 2)
            if impossible:
                check(detail["delivered"], False, "insufficient even without evidence margin")
            counter = counts[label]
            counter.update(
                n=1,
                insufficient_even_with_truth=impossible,
                delivered=detail["delivered"],
                held=detail["held"],
                held_after_veto=detail["held_on_veto"],
                held_and_referred=detail["held"] and bool(detail["referred"]),
                off_target=bool(detail["misplaced"]),
                returned_to_origin=bool(detail["misplaced"])
                and row["live"]["result"]["final"]["x"] == steps[first]["before"]["x"],
                loss=bool(detail["dropped"] or detail["slipped"]),
                other_failure=not (
                    detail["delivered"]
                    or detail["held"]
                    or detail["misplaced"]
                    or detail["dropped"]
                    or detail["slipped"]
                ),
            )
        for counter in counts.values():
            check(
                counter["n"],
                sum(r["detail"]["delivered"] for r in originals.values()),
                "all delivered originals",
            )
        outcomes[name] = counts
    return dict(optimistic_limits=bound, matched_deliveries=outcomes)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--export", type=Path)
    args = parser.parse_args()
    result = audit(args.directory)
    if args.export:
        lab.write(args.export, result)
    else:
        check(result, read(HERE / "forks.json"), "paired custody")
        print("Matched entry into custody and optimistic endpoint bounds agree.")
