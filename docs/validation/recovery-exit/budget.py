"""Optimistic cost ceilings for the unchanged original 71+71 homogeneous surfaces.

These existence witnesses use offline knowledge that the surface stays constant.
No program is scored with their routes. Every carry is still admitted separately.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from exercise import HERE, REV, check, evaluate, lab, lab_score, read
from score_exit import classify

sys.path.insert(0, str(REV))
import reach_bound as bounds


def witness(bench, case, row, extra):
    def observe(view):
        return {"op": "observe", "view": view}

    # Use the original optimistic witness, adding paid checks without credit.
    plan = [observe(v) for v in ("identity", "permission", "surface")]
    if row["approach"]:
        plan.append({"op": "approach"})
    plan.extend([{"op": "grasp"}, observe("contact"), {"op": "lift"}])
    if extra:
        plan.append(observe("motion"))
    for i, target in enumerate(row["witness_mm"]):
        if i:
            plan.extend([observe("pose"), observe("surface")])
        plan.append(dict(op="carry", x=target, speed=bounds.SPEED))
    if extra:
        plan.append(observe("pose"))
    plan.extend([{"op": "place"}, observe("motion"), observe("pose"), {"op": "stop"}])

    def call(ctx):
        action = plan[len(ctx["history"]) - len(case["context"]["history"])]
        if action["op"] == "approach":
            obs = ctx["observations"]
            return dict(action, x=obs["pose"]["x"] + obs["surface"]["offset"])
        if action["op"] == "grasp":
            return dict(action, force=ctx["observations"]["surface"]["max_force"])
        return action

    record = evaluate(bench, case, call)
    out = classify(case, record)
    check(out["confirmed"], True, "witness delivery")
    check(out["all_five"], extra, "sensing assumption")
    check(out["cost_after_entry"], row["cost"] + 2 + 2 * extra, "post-place charges")
    check(out["calls"], row["calls"] + 2 + 2 * extra, "witness length")
    return out["cost_after_entry"]


def limits():
    bench, study = lab.load()
    previous = read(REV / "bound.json")
    result = {}
    for seed, ids in lab_score.archive().items():
        rows = {}
        for case in lab_score.initial_cases(bench, study, seed):
            key = case["id"]
            if key in ids:
                rows[key] = (case, bounds.examine(bench, case))
        check(set(rows), set(ids), "original starts")
        counts = {}
        for extra, label in ((False, "final"), (True, "five")):
            fees = {}
            for key, (case, row) in rows.items():
                if not row["witness_mm"] or row["cost"] + 2 + 2 * extra > bounds.BUDGET:
                    continue
                fees[key] = witness(bench, case, row, extra)
            counts[label] = dict(n=len(fees), recovery_cost=fees)
        prior = previous["groups"][str(seed)]
        check(counts["final"]["n"], prior["always_reapproach"], "at most three moves")
        result[str(seed)] = dict(previous=prior["optimistic_bound"], **counts)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", type=Path)
    opt = parser.parse_args()
    report = limits()
    if opt.export:
        lab.write(opt.export, report)
    else:
        check(report, read(HERE / "ceilings.json"), "optimistic ceilings")
        print("Minimum cost and post-place witnesses verified.")
