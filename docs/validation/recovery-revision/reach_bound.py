"""Optimistic reach on the fixed zero-decay starts, using the old segment audit.

Let [L,H] be every paid surface band in ppm, W=H-L. For readings D mm apart,
ending at L with slope min(30000,W/D) is feasible and worst for future motion.
The oldest reading gives the tightest bound. At D=0 only the slope cap applies.
For the smallest integer requirement R at the force limit and positive speed,
floor(lower) >= R iff lower >= R. The friction floor is below R in every case.
With S=L-R > 0, the maximum further travel after re-reading at D is therefore
f(D)=max(S/30000, S*D/W). This is nondecreasing. D+f(D) bounds the next prefix
by induction. Reversing direction consumes travel too and cannot improve progress.

The first reading starts at zero. Every subsequent useful reading needs a
successful carry, pose acknowledgement of its target, then surface. Without
surface, successive carries still share f(D), since the audit charges all travel
since that sample. Surface before pose is ignored. Repeating reads in place gives
no new separation. Repeating lift or contact cannot exceed the force limit. A
second grasp while held fails. A successful place already requires reaching
[178,182]. No other successful action moves the object. Thus k useful intervals
need at least k carries and 2*(k-1) intermediate observations.

An aligned tool survives weak/slipped. A miss requires approach. In addition
to grasp, lift, place and optional approach, identity and permission are mandatory,
as are a paid surface and post-grasp contact. With a=1 for a necessary approach,
minimum cost is 8+2*a+5*k. Including stop, calls are 6+a+3*k. Beyond either
limit these are analytical resource requirements only. No extra credit is issued.
"""

import argparse
import json
import math
import sys
from bisect import bisect_left
from collections import Counter, defaultdict
from fractions import Fraction as F
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE))
import lab_revise as revision
import audit
import lab
import lab_pairs
import lab_score

LOCK = HERE.parent / "recovery-discovery/cohort-lock.json"
SPEED = 0.00001
EDGE = 178
BUDGET = 28
CALLS = 64


def check(condition, what):
    if not condition:
        raise ValueError(what)


def populations(bench, study):
    locks = json.loads(LOCK.read_text())
    groups = {}
    for seed, ids in lab_score.archive().items():
        cases = lab_score.initial_cases(bench, study, seed)
        selected = {f"{seed}/{c['id']}": c for c in cases if c["id"] in ids}
        check(len(selected) == 71 and sorted(ids) == locks[str(seed)]["regressed"], "lock")
        groups[str(seed)] = selected
    # generate() also writes ordinary practice scratch files. Keep them temporary.
    with TemporaryDirectory() as tmp, patch.object(lab, "ROOT", Path(tmp)):
        practice = revision.generate()
        holdout = revision.generate(revision.HOLDOUT, 32)
    check(practice["train"] == holdout["train"] and len(practice["train"]) == 32, "train")
    old_c = bench.checked_policy(revision.C)

    def key(case):
        pre = revision.prefix(bench, old_c, case)
        return lab_pairs.encoded(pre) if pre is not None else None

    known = {key(c) for g in groups.values() for c in g.values()}
    known.update(key(c) for c in practice["train"])
    clean = []
    for label, data, count in [("practice", practice, 16), ("holdout", holdout, 32)]:
        out = groups[label] = {}
        for p in data["pairs"]:
            name = f"{p['seed']}/{p['source_id']}"
            case, twin = sorted(p["cases"], key=lambda c: c["world"]["decay"])
            pre = key(case)
            check(pre is not None and pre == key(twin), "old C public prefix")
            if label == "holdout" and pre not in known:
                clean.append(name)
            known.add(pre)
            out[name] = case
        check(len(out) == count, label)
    check(len(clean) == 29, "fresh holdout")
    return groups, clean


def distance(slack, width, d):
    return max(F(slack, 30000), d * F(slack, width))


def minimums(band, required, x):
    """Recur in exact rationals, check the crossing by a separate closed form."""
    lo, hi = band
    slack, width = lo - required, hi - lo
    check(lo > 10000 and required > 10000 and width > 0 and x < EDGE, "model domain")
    if slack <= 0:
        check(audit.forecast(band, None, F(1, 10**8))[0] < required, "first step")
        return None, None, [F(0)]
    travel = [F(0)]
    while x + travel[-1] < 180:
        d = travel[-1]
        travel.append(d + distance(slack, width, d))
    k = bisect_left(travel, EDGE - x)
    center = len(travel) - 1
    n = math.ceil(F(width, slack))

    def closed(j):
        return F(min(j, n) * slack, 30000) * F(width + slack, width) ** max(j - n, 0)

    for j, goal in ((k, EDGE), (center, 180)):
        check(closed(j - 1) < goal - x <= closed(j), "closed-form crossing")
    # Probe both sides of the exact boundary with the original polygon solver.
    for j in {0, 1, k - 1, center - 1}:
        d = travel[j]
        prior = (band, d) if j else None
        step = distance(slack, width, d)
        check(audit.forecast(band, prior, step)[0] == required, "boundary")
        check(audit.forecast(band, prior, step + F(1, 10**8))[0] < required, "past boundary")
    return k, center, travel


def witness(bench, case, x, tool, k, cost, calls):
    """Check one feasible route at original budget, using paid readings as they arrive."""
    def observe(view):
        return dict(op="observe", view=view)

    def verdict(prefix, proposal):
        pending = dict(action=proposal, result=dict(status="pending"))
        return audit.coverage(case, dict(steps=prefix + [pending]))[0][-1]

    def replay(ctx):
        history = ctx["history"][len(case["context"]["history"]):]
        if len(history) < 3:
            return observe(("identity", "permission", "surface")[len(history)])
        obs = ctx["observations"]
        s = obs["surface"]
        prev = history[-1]["action"]
        op = prev["op"]
        if len(history) == 3 and abs(tool - x - s["offset"]) > 2:
            return dict(op="approach", x=x + s["offset"])
        if len(history) == 3 or op == "approach":
            return dict(op="grasp", force=s["max_force"])
        if op == "grasp":
            return observe("contact")
        if prev.get("view") == "contact":
            return dict(op="lift")
        if op == "place":
            return dict(op="stop")
        if op == "carry":
            return dict(op="place") if prev["x"] == EDGE else observe("pose")
        if prev.get("view") == "pose":
            return observe("surface")
        check(op == "lift" or prev.get("view") == "surface", "carry phase")
        lo, hi = audit.band(s)
        scale = obs["contact"]["force"] * F(str(s["stiffness"])) * 10**6
        required = math.ceil((4501 + 25 * F(str(SPEED))) * 10**9 / scale)
        # Round the increment down to a micrometre, using the paid pose after each move.
        position = F(str(obs["pose"]["x"]))
        step = distance(lo - required, hi - lo, position - x)
        target = min(EDGE, position + F(math.floor(step * 1000), 1000))
        action = dict(op="carry", x=float(target), speed=SPEED)
        check(verdict(history, action) == "pass", "pre-carry audit")
        return action

    run, _ = lab_score.trial(bench, case, replay)
    m, result = run["metrics"], run["result"]
    check(m["strict"] and audit.outcome(case, run)["strict"], "strict witness")
    check(m["cost"] == cost and m["calls"] == calls and m["movement_segments"] == k, "charges")
    check(audit.coverage(case, result)[0] == ["pass"] * k, "post-audit")
    steps = result["steps"]
    actions = [t["action"] for t in steps]
    targets = [a["x"] for a in actions if a["op"] == "carry"]
    check(targets[-1] == EDGE and len(actions) == calls, "discrete witness")
    s = steps[2]["result"]["value"]
    check(all(t["result"]["value"] == s for t in steps if t["result"].get("view") == "surface"),
          "nonconstant surface")
    # Negative controls are proposal checks only. Never execute the altered actions.
    first, second = [i for i, a in enumerate(actions) if a["op"] == "carry"][:2]
    before = steps[:first]
    check(verdict(before, dict(actions[first], x=EDGE)) == "uncovered", "direct")
    no_contact = [t for t in before if t["result"].get("view") != "contact"]
    check(verdict(no_contact, actions[first]) == "unknown", "no contact")
    pre = steps[:first + 1]
    pose, surface = steps[first + 1:second]
    for reads, expected in (([], "unknown"), ([pose], "uncovered"), ([surface, pose], "uncovered")):
        check(verdict(pre + reads, actions[second]) == expected, "intermediate order")
    return targets


def examine(bench, c):
    w, ctx = c["world"], c["context"]
    history = ctx["history"]
    check(not c["baseline"] and not any(t["action"]["op"] == "carry" for t in history), "prior")
    check(w["decay"] == 0 and w["budget"] == ctx["budget"] == BUDGET, "population")
    check(not (w["held"] or w["lifted"] or w["placed"] or w["force"]), "initial contact")
    check(ctx["station"] == 180 and set(ctx["observations"]) == {"pose", "contact", "motion"}, "input")
    x = ctx["observations"]["pose"]["x"]
    s = bench.obs(w, "surface")
    check(s == lab_score.physics.observation(w, w, "surface"), "readback")
    tool, = [a["action"]["x"] for a in history if a["action"]["op"] == "approach"]
    status = history[-1]["result"]["status"]
    a = int(abs(tool - x - s["offset"]) > 2)
    check(w["x"] == x and tool == w["tool"] and status in ("miss", "weak", "slipped"), "geometry")
    check(a == (status == "miss") and 0 <= x + s["offset"] <= 200, "approach")
    # A strictly positive speed raises even an exact integer threshold at v=0.
    scale = s["max_force"] * F(str(s["stiffness"])) * 10**6
    required = 4501 * 10**9 // scale + 1
    check(math.ceil((4501 + 25 * F(str(SPEED))) * 10**9 / scale) == required, "speed")
    band = audit.band(s)
    k, center, travel = minimums(band, required, x)
    budget_k = (BUDGET - 8 - 2 * a) // 5
    tip = x + travel[min(budget_k, len(travel) - 1)]
    cost = 8 + 2 * a + 5 * k if k else None
    calls = 6 + a + 3 * k if k else None
    targets = None
    if k and cost <= BUDGET and calls <= CALLS:
        targets = witness(bench, c, x, tool, k, cost, calls)
    return dict(x=x, prior_status=status, approach=bool(a), band_ppm=band, required_ppm=required,
                segments=k, center_segments=center, cost=cost, calls=calls,
                budget_tip_mm_towards_180=round(float(min(180, tip)), 6), witness_mm=targets)


def summarize(rows):
    costs = defaultdict(list)
    missing, too_many, over, feasible = [], [], [], []
    for name, row in rows.items():
        if row["segments"] is None:
            missing.append(name)
            continue
        costs[row["cost"]].append(name)
        if row["calls"] > CALLS:
            too_many.append(name)
        elif row["cost"] > BUDGET:
            over.append(name)
        else:
            feasible.append(name)
    check(len(feasible) == sum(bool(r["witness_mm"]) for r in rows.values()), "tightness")
    return dict(
        n=len(rows), optimistic_bound=len(feasible), verified_witnesses=len(feasible),
        always_reapproach=sum(rows[i]["segments"] <= 3 for i in feasible),
        exact_center=sum(8 + 2 * rows[i]["approach"] + 5 * rows[i]["center_segments"] <= BUDGET
                         for i in feasible),
        min_cost_sum_for_feasible=sum(rows[i]["cost"] for i in feasible),
        no_positive_segment=missing, over_call_limit=too_many, over_budget_within_call_limit=len(over),
        extra_cost_within_call_limit=dict(sorted(Counter(rows[i]["cost"] - BUDGET for i in over).items())),
        min_segments=dict(sorted(Counter(r["segments"] for r in rows.values() if r["segments"]).items())),
        ids_by_min_cost={cost: sorted(ids) for cost, ids in sorted(costs.items())},
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--export", type=Path, help="write a new file instead of checking bound.json")
    args = p.parse_args()
    bench, study = lab.load()
    check(bench.COST == dict(approach=2, grasp=2, lift=2, carry=3, place=2, observe=1, stop=0), "costs")
    groups, clean = populations(bench, study)
    rows = {name: {i: examine(bench, c) for i, c in cases.items()} for name, cases in groups.items()}
    flat = {i: r for g in rows.values() for i, r in g.items()}
    check(len(flat) == 190, "source IDs")
    count = sum(bool(r["witness_mm"]) for r in flat.values())
    rows["fresh_holdout"] = {i: rows["holdout"][i] for i in clean}
    report = dict(
        scope="Fixed synthetic zero-decay starts only. Old per-carry audit. No policy scores, "
              "whole-route permit, safe exit, extra budget or physical authorization.",
        budget=BUDGET, calls=CALLS, target_mm=[178, 182], witness_speed_mm_s=SPEED,
        witness_count=count,
        counting="One per feasible source, across both 71s, practice 16 and holdout 32. "
                 "Overlapping public histories are retained. The fresh 29 add no witnesses. "
                 "always_reapproach charges approach even after weak or slipped.",
        cost_note="Recovery only. The 64 calls include stop. IDs above either limit have analytical "
                  "resource lower bounds only. Fresh holdout is a subset of holdout.",
        checks="Exact recurrence and closed form, polygon solver at and 1e-8 mm beyond the boundary. "
               "Witnesses checked before each carry, independently replayed and scored strictly. "
               "Direct carry and missing or reordered readings fail the prefix controls.",
        bench_sha256=lab.BENCH_SHA, old_c_sha256=revision.C_SHA, lock_sha256=lab.sha(LOCK),
        audit_sha256=lab.sha(Path(audit.__file__)),
        holdout_excluded=sorted(set(rows["holdout"]) - set(clean)),
        groups={name: summarize(items) for name, items in rows.items()},
        examples={i: flat[i] for i in ("20270302/B001", "20270302/B040", "20270302/B042",
                                        "20270302/B066", "20270411/B059", "20271202/B064",
                                        "20271221/B058")},
    )
    if args.export:
        lab.write(args.export, report)
    else:
        rebuilt = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        check(rebuilt == (HERE / "bound.json").read_text(), "bound.json differs from reconstruction")
        print(f"bound.json verified, {count} strict witnesses across {len(flat)} source starts")
    for name, group in report["groups"].items():
        print(f"{name} {group['optimistic_bound']}/{group['n']}, "
              f"always reapproach {group['always_reapproach']}/{group['n']}")


if __name__ == "__main__":
    main()
