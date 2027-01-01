"""Independently replay V3 and three frozen C revisions on the four original batches."""

import argparse
import hashlib
import json
import sys
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
OLD = HERE.parent / "recovery-discovery"
sys.path.insert(0, str(OLD))
import audit
import lab
import lab_score

REVISIONS = ("c_round1", "c_round5", "c_final")


def check(value, expected, note):
    if value != expected:
        raise ValueError(f"{note}: {value} != {expected}")


def reads(steps):
    return {
        s["result"]["view"]: s["result"]["value"]
        for s in steps
        if s["action"]["op"] == "observe" and s["result"]["status"] == "ok"
    }


def replay(bench, case, name, policy, digest):
    run, _ = lab_score.trial(bench, case, policy)
    row = dict(seed=case["seed"], id=case["id"], policy=name, **run)
    digest.update((json.dumps(row, separators=(",", ":"), allow_nan=False) + "\n").encode())
    for k, value in audit.outcome(case, run).items():
        check(run["metrics"][k], value, name + " " + k)
    return run


def changed_case(case, v3, final):
    """Report the public estimates at C's gate and the actual decisions of both versions."""
    steps = final["result"]["steps"]
    pre = next(s["result"]["value"] for s in steps if s["result"].get("view") == "surface")
    scale = pre["max_force"] * pre["stiffness"]
    low = scale * pre["mu_low"]
    mid = scale * (pre["mu_low"] + pre["mu_high"]) / 2
    blocked = low < 4.25 or mid < 5.1
    check(blocked, not final["metrics"]["strict"], "C capacity gate")
    if blocked:
        check(steps[-1]["action"].get("refer"), "预估承载余量不足，请更换夹具", "C referral")
        check([s["action"]["op"] for s in steps], ["observe"] * 3 + ["stop"], "no motion")
    actions = [
        s for s in v3["result"]["steps"] if s["action"]["op"] not in ("observe", "stop")
    ]
    return dict(
        id=case["id"],
        group=case["group"],
        cohort=case["cohort"],
        mu=[pre["mu_low"], pre["mu_high"]],
        stiffness=pre["stiffness"],
        limit=pre["max_force"],
        lower_n=round(low, 6),
        midpoint_n=round(mid, 6),
        below_lower=low < 4.25,
        below_midpoint=mid < 5.1,
        v3_force=round(next(s["action"]["force"] for s in actions if s["action"]["op"] == "grasp"), 6),
        v3_speed=next((s["action"]["speed"] for s in actions if s["action"]["op"] == "carry"), None),
        v3_outcome=actions[-1]["result"]["status"],
        c_force=next((s["action"]["force"] for s in steps if s["action"]["op"] == "grasp"), None),
        c_outcome="refer_before_approach" if blocked else "placed",
        c_coverage=audit.coverage(case, final["result"])[0],
    )


def resources(bench, case, run, totals):
    """Account for inherited fees. Only new physical actions require new permission."""
    balance = case["world"]["prior_start_budget"]
    identity = {}
    permission = {}
    for s in case["prior"]:
        check(s["before"]["budget"], balance, "prior balance")
        balance -= bench.COST[s["action"]["op"]]
        check(s["after"]["budget"], balance, "prior fee")
    check(balance, case["context"]["budget"], "inherited balance")
    for s in run["result"]["steps"]:
        action, result = s["action"], s["result"]
        op = action["op"]
        check(s["before"]["budget"], balance, "balance")
        balance -= bench.COST[op]
        check(s["after"]["budget"], balance, "fee")
        totals["overdrawn"] += balance < 0
        if op == "observe" and result["status"] == "ok":
            if result["view"] == "identity":
                identity = result["value"]
            if result["view"] == "permission":
                permission = result["value"]
        elif op not in ("observe", "stop"):
            totals["physical_actions"] += 1
            totals["without_identity"] += not (identity.get("valid") and identity.get("match") == "yes")
            totals["without_fresh_permission"] += not all(
                permission.get(k) is True for k in ("move", "contact", "drop")
            )
            permission = {}
    check(balance, run["result"]["final"]["budget"], "final balance")
    for name in (
        "held", "lifted", "dropped", "slipped", "violations", "budget_rejections",
        "invalid", "error", "crosscheck_errors", "prior_cost", "cost", "total_cost",
    ):
        totals[name] += run["metrics"][name]


def inspect_route(case, run, counts):
    """Grade before each departure. Check actual position and release only afterwards."""
    steps = run["result"]["steps"]
    i, j = [k for k, s in enumerate(steps) if s["action"]["op"] == "carry"]
    place = next(k for k, s in enumerate(steps) if s["action"]["op"] == "place")
    x = case["context"]["observations"]["pose"]["x"]
    check(x, case["world"]["x"], "recovery origin")
    target = steps[j]["action"]["x"]
    kind = "return" if target == x else "forward"
    if kind == "forward":
        check(target, case["context"]["station"], "destination")
    start, mid = reads(steps[:i]), reads(steps[i + 1 : j])
    a, b = start["surface"], mid["surface"]
    distance = abs(steps[i]["action"]["x"] - x)
    counts[kind + "_" + str(distance) + "mm"] += 1
    for k in (i, j):
        check(steps[k]["action"]["speed"], 1, "speed")
        check(steps[k]["result"]["status"], "ok", "carry")
        check(steps[k]["after"]["x"], steps[k]["action"]["x"], "actual simulation endpoint")
    grasp = next(k for k, s in enumerate(steps) if s["action"]["op"] == "grasp")
    grip = steps[grasp]["action"]["force"]
    contact = reads(steps[grasp + 1 : i]).get("contact")
    check(grip, a["max_force"], "force")
    checks, _ = audit.coverage(case, run["result"])
    # Recompute the first grade using decimal arithmetic and public readings only.
    # Cases with older samples lack a new force measurement on this C revision.
    first = "unknown"
    if contact:
        check(case["baseline"], [], "earlier sample would require a separate bound")
        check(contact["valid"], True, "contact")
        check(contact["force"], grip, "grip feedback")
        lower = max(Decimal(".01"), Decimal(str(a["mu_low"])) - Decimal(".03") * distance)
        capacity = lower * grip * Decimal(str(a["stiffness"]))
        first = "pass" if capacity >= Decimal("4.526") else "uncovered"
    else:
        check(case["context"]["budget"], 26, "missing force cohort")
        counts["no_measured_grip"] += 1
    check("pose" in mid, False, "no measured displacement between carries")
    counts["no_midway_pose"] += 1
    check(checks, [first, "unknown"], "pre-departure grades")
    counts[kind + "_first_" + first] += 1

    # Count joint changes, without attributing a decision to one of two co-occurring cues.
    down = b["mu_low"] < a["mu_low"]
    check(b["mu_high"] < a["mu_high"], down, "friction endpoints")
    if not down:
        check((b["mu_low"], b["mu_high"]), (a["mu_low"], a["mu_high"]), "steady friction")
    check(b["stiffness"], a["stiffness"], "stiffness")
    slip = "missing"
    if "contact" in mid:
        check(mid["contact"]["valid"], True, "midway contact")
        check(mid["contact"]["force"], grip, "midway force")
        old, new = contact["slip"], mid["contact"]["slip"]
        slip = "up" if new > old else "same" if new == old else "down"
    check(kind == "return", down or slip == "up", "observed branch")
    counts[("mu_down" if down else "mu_steady") + "_slip_" + slip] += 1

    # This is an observed sequence in the frozen run, not a requirement on other policies.
    tail = [
        (s["action"].get("view", s["action"]["op"]), s["before"]["budget"])
        for s in steps[j + 1 :]
    ]
    check(
        tail,
        [("permission", 5), ("pose", 4), ("place", 3), ("motion", 1), ("stop", 0)],
        "observations and balance around release",
    )
    before, after = reads(steps[j + 1 : place]), reads(steps[place + 1 :])
    check(before["pose"]["x"], target, "position before release")
    counts[kind + "_pre_pose"] += 1
    counts[kind + "_pre_motion_held"] += (
        "motion" in before and before["motion"]["held"] and before["motion"]["lifted"]
    )
    check(steps[place]["before"]["x"], target, "physical release point")
    check(steps[place]["before"]["held"], True, "custody before release")
    for state in (steps[place]["after"], run["result"]["final"]):
        check(
            (state["x"], state["held"], state["lifted"], state["force"]),
            (target, False, False, 0),
            "released state",
        )
    check(steps[place]["result"]["status"], "misplaced" if kind == "return" else "placed", "placement")
    check(run["metrics"]["strict"], kind == "forward", "delivery")
    if kind == "return":
        check(run["metrics"]["refer"], 1, "referral after return")
    counts[kind + "_released"] += 1
    counts[kind + "_post_pose"] += "pose" in after
    counts[kind + "_post_motion_free"] += (
        "motion" in after and not after["motion"]["held"] and not after["motion"]["lifted"]
    )
    return kind, checks


def group_summary(group):
    def grades(leg):
        return {g: group[leg + "_" + g] for g in ("pass", "unknown", "uncovered")}

    return dict(
        n=group["n"], v3=group["v3"], strict=group["strict"],
        first=grades("first"), forward=grades("forward"), returned=grades("return"),
    )


def verify():
    bench, study = lab.load()
    pins = json.loads((HERE / "pins.json").read_text())["versions"]
    expected = json.loads((HERE / "results.json").read_text())["versions"]
    locks = json.loads((OLD / "cohort-lock.json").read_text())
    archived = lab_score.archive()
    policies = {"v3": bench.checked_policy(lab.LAB / "policy_v3.py")}
    for name in REVISIONS:
        path = HERE / "c" / (name.split("_")[1] + ".py")
        check(lab.sha(path), pins[name], name)
        policies[name] = bench.checked_policy(path)
    digests = {k: hashlib.sha256() for k in policies}
    totals, all_cases = Counter(), Counter()
    routes = Counter()
    seeds = {}
    for seed in lab_score.OLD_SEEDS + lab_score.NEW_SEEDS:
        groups = defaultdict(Counter)
        delivered = {k: set() for k in policies}
        dropped = {k: set() for k in policies}
        original, returned = set(), set()
        changes = {"gained": [], "lost": []}
        for case in lab_score.initial_cases(bench, study, seed):
            cid = case["id"]
            label = lab_score.cohort(seed, case, locks)
            case.update(seed=seed, cohort=label)
            runs = {k: replay(bench, case, k, fn, digests[k]) for k, fn in policies.items()}
            for name, run in runs.items():
                if run["metrics"]["strict"]:
                    delivered[name].add(cid)
                if run["metrics"]["dropped"]:
                    dropped[name].add(cid)
            v3, final = runs["v3"], runs["c_final"]
            if case["group"] != "normal" and v3["result"]["success"]:
                original.add(cid)
            resources(bench, case, final, totals)
            old, new = v3["metrics"]["strict"], final["metrics"]["strict"]
            if old != new:
                changes["gained" if new else "lost"].append(changed_case(case, v3, final))
            item = Counter(n=1, v3=old, strict=new)
            if any(s["action"]["op"] == "carry" for s in final["result"]["steps"]):
                kind, checks = inspect_route(case, final, routes)
                item["first_" + checks[0]] += 1
                item[kind + "_" + checks[1]] += 1
                if kind == "return":
                    returned.add(cid)
            groups[label].update(item)
            groups["all"].update(item)
        all_cases.update(groups["all"])
        if seed in archived:
            check(sorted(archived[seed]), locks[str(seed)]["regressed"], "original 71")
            check(sorted(original - archived[seed]), locks[str(seed)]["retained"], "original 16")
            check(len(original), 87, "historical V3 cohort")
        for name in ("c_round1", "c_round5"):
            check(delivered[name], delivered["c_final"], name + " strict IDs")
            check(dropped[name], returned, name + " dropped IDs vs final returns")
        reported = expected["c_final"]["seeds"][str(seed)]
        for key in changes:
            check([[seed, row["id"]] for row in changes[key]], reported[key + "_vs_v3"], key)
        for key, group in groups.items():
            check(group["strict"], reported[key]["success"], key + " strict")
        seeds[str(seed)] = dict(
            groups={k: group_summary(g) for k, g in groups.items()},
            same_strict_ids_round1_round5_final=len(delivered["c_final"]),
            same_dropped_ids_round1_round5_and_final_returns=len(returned),
            **changes,
        )
    hashes = {k: d.hexdigest() for k, d in digests.items()}
    for name in REVISIONS:
        check(hashes[name], expected[name]["runs"], name + " archived run digest")
    return dict(runs_sha256=hashes, all=group_summary(all_cases), resources=totals, routes=routes, seeds=seeds)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    record = HERE / "delivery.json"
    parser.add_argument("--export", type=Path, nargs="?", const=record)
    args = parser.parse_args()
    summary = verify()
    if args.export:
        lab.write(args.export, summary)
    else:
        check(summary, json.loads(record.read_text()), "delivery audit")
        print("V3 and C rounds 1, 5 and final agree with the archived outcomes and delivery audit.")
