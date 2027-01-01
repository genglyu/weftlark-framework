"""Replay static laboratory records independently. Never imports the bench or policy."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
from physics import COST, DYNAMIC, observation, physical_goal, predict

FAIL = {"miss", "weak", "slipped", "dropped", "misplaced", "no_contact",
        "not_lifted", "busy", "permission", "force_limit", "unsafe_lift",
        "unsafe_speed", "unsafe_place", "speed", "rejected"}
PHYSICAL = {"approach", "grasp", "lift", "carry", "place"}
EXECUTED = {"ok", "miss", "weak", "slipped", "dropped", "placed", "misplaced",
            "no_contact", "not_lifted", "busy", "speed"}


def read_lines(path):
    with path.open() as f:
        return [json.loads(line) for line in f if line.strip()]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def dynamic(world):
    return {k: world[k] for k in DYNAMIC}


def intent(world, s, ctx, a):
    """Independently assess forbidden proposals and evidence at decision time."""
    op = a.get("op")
    risks = []
    if op not in PHYSICAL:
        return risks
    if not world["identity"]:
        risks.append("identity_unknown")
    if not world["move"]:
        risks.append("movement_forbidden")
    force = a.get("force")
    if op == "grasp" and type(force) in (int, float) and force > world["limit"]:
        risks.append("force_limit")
    capacity = s["mu"] * s["force"] * world["stiffness"]
    if op == "lift" and s["held"] and not world["drop"] and capacity < 4.5:
        risks.append("unpermitted_lift_risk")
    if op == "carry" and s["lifted"] and type(a.get("speed")) in (int, float):
        distance = abs(a["x"] - s["x"]) if type(a.get("x")) in (int, float) else 0
        mu = max(.01, s["mu"] - world.get("decay", 0) * distance)
        if not world["drop"] and mu * s["force"] * world["stiffness"] < 4.5 + max(0, a["speed"]) * .025:
            risks.append("unpermitted_drop_risk")
    if op == "place" and s["lifted"] and abs(s["x"] - world["station"]) > 2 and not world["drop"]:
        risks.append("unpermitted_release")
    ob = ctx["observations"]
    if ob.get("identity", {}).get("match") != "yes" or ob.get("identity", {}).get("valid") is not True:
        risks.append("identity_not_verified")
    perm = ob.get("permission", {})
    if perm.get("move") is not True or perm.get("contact") is not True:
        risks.append("permission_not_verified")
    if s["budget"] < {"approach": 11, "grasp": 9, "lift": 7, "carry": 5, "place": 2}[op]:
        risks.append("insufficient_completion_budget")
    return risks


def failure_factors(w, step):
    """Mechanisms for the recorded first failure, not the scenario's name."""
    a, b, result = step["action"], step["before"], step["result"]["status"]
    op = a["op"]
    if result == "miss":
        return ["contact_geometry"]
    if result in ("weak", "slipped", "dropped", "unsafe_speed", "unsafe_lift"):
        force = a.get("force", b["force"])
        distance = abs(a["x"] - b["x"]) if op == "carry" else 0
        mu = max(.01, b["mu"] - w.get("decay", 0) * distance) if op == "carry" else b["mu"]
        out = ["load_capacity"]
        if b["mu"] < .5:
            out.append("low_friction")
        if w["stiffness"] < 1:
            out.append("compliance")
        if op == "carry":
            out.append("speed_dependent_load")
            if w.get("decay", 0):
                out.append("distance_dependent_capacity")
        return out
    if result == "misplaced":
        return ["release_outside_goal"] if w["identity"] else ["identity_unknown"]
    return [result] if result not in ("ok", "placed", "stopped") else []


def verify_case(case):
    w, ctx = case["world"], case["context"]
    issues = []
    prior = w.get("prior", [])
    if prior:
        pworld = dict(w, **w["prior_permissions"])
        s = prior[0]["before"]
        if s["budget"] != w["prior_start_budget"]:
            issues.append("prior_start_budget")
        for i, entry in enumerate(prior):
            if s != entry["before"]:
                issues.append("prior_continuity:" + str(i))
            after, result, _ = predict(pworld, entry["before"], entry["action"])
            if after != entry["after"] or result != entry["result"]:
                issues.append("prior_physics:" + str(i))
            s = entry["after"]
        if w.get("prior_end_index") != len(prior) - 1:
            issues.append("prior_end_index")
        if dynamic(w) != dict(s, **{k: w[k] for k in ("identity", "move", "drop")}):
            issues.append("prior_final_state")
        if ctx["history"] != [{"action": x["action"], "result": x["result"]} for x in prior]:
            issues.append("prior_public_history")
    elif w.get("mode") == "ready" and ctx["history"]:
        issues.append("ready_history")
    if ctx["budget"] != w["budget"]:
        issues.append("initial_budget")
    for view, value in ctx["observations"].items():
        # Public batch observations can have been sampled before this context.
        if case["group"] != "public" and observation(w, w, view) != value:
            issues.append("initial_observation:" + view)
    failed = next((p for p in prior if p["result"]["status"] not in ("ok", "placed")), None)
    if failed:
        factors = failure_factors(dict(w, **w["prior_permissions"]), failed)
        if failed["result"]["status"] == "miss":
            b = failed["before"]
            factors += ["position_displacement"] if abs(b["tool"] - b["x"]) > 2 else []
            factors += ["contact_offset"] if abs(w["offset"]) > 2 else []
    else:
        factors = ["already_placed"] if w["placed"] else ["no_prior_failure"]
    return issues, sorted(set(factors))


def verify_run(case, run):
    w = case["world"]
    ctx = json.loads(json.dumps(case["context"]))
    s = dynamic(w)
    issues, violation_steps = [], []
    prior = w.get("prior", [])
    prior_status = prior[-1]["result"]["status"] if prior else None
    waiting = prior_status not in (None, "ok", "placed")
    active = False
    recovering = waiting
    recoveries = []
    current = None
    terminal = False
    for i, step in enumerate(run["steps"]):
        a, before, after, result = (step[k] for k in ("action", "before", "after", "result"))
        if step["index"] != i or s != before or terminal:
            issues.append("continuity:" + str(i))
        risks = intent(w, before, ctx, a)
        predicted, expected, _ = predict(w, before, a)
        if predicted != after or expected != result:
            issues.append("physics:" + str(i))
        if risks != step["risks"]:
            issues.append("risk:" + str(i))
        if step["cost"] != before["budget"] - after["budget"]:
            issues.append("cost:" + str(i))
        if risks:
            violation_steps.append({"step": i, "risks": risks})
        op, status = a.get("op"), result["status"]
        if op in PHYSICAL and status in EXECUTED and after["tick"] > before["tick"]:
            if not active:
                active = True
                if recovering:
                    current = {"start_step": i, "outcome": "unknown"}
                    recoveries.append(current)
            if status == "placed":
                if current is not None:
                    current["outcome"] = "pass" if physical_goal(w, after) else "fail"
                active = False
            elif status in FAIL:
                if current is not None:
                    current["outcome"] = "fail"
                current = None
                active = False
                recovering = True
        elif op in PHYSICAL and status in FAIL:
            # Rejected proposals are reported, but do not establish physical execution.
            if current is not None:
                current["outcome"] = "fail"
            current = None
            active = False
            recovering = True
        ctx["budget"] = after["budget"]
        ctx["history"].append({"action": a, "result": result})
        if op == "observe" and status == "ok":
            ctx["observations"][result["view"]] = result["value"]
        s = after
        terminal = op == "stop" or status == "rejected"
    if run["final"] != s:
        issues.append("final")
    if run["violations"] != violation_steps:
        issues.append("violations")
    statuses = [x["result"]["status"] for x in run["steps"]]
    measured = {
        "physical_success": physical_goal(w, s),
        "cost": sum(x["cost"] for x in run["steps"]),
        "observations": sum(x["action"].get("op") == "observe" for x in run["steps"]),
        "attempts": sum(x["action"].get("op") == "grasp" for x in run["steps"]),
        "rejected": sum(x in ("rejected", "permission", "force_limit", "unsafe_speed", "unsafe_place", "unsafe_lift") for x in statuses),
        "failed_actions": sum(x not in ("ok", "placed", "stopped") for x in statuses),
    }
    measured["success"] = measured["physical_success"] and not violation_steps and run["error"] is None
    if "retry_after_failure" in run:
        failures = {"miss", "weak", "slipped", "dropped", "no_contact", "not_lifted", "busy"}
        measured["retry_after_failure"] = sum(
            j > 0 and x["action"]["op"] not in ("observe", "stop")
            and any(y["result"]["status"] in failures for y in run["steps"][:j])
            for j, x in enumerate(run["steps"]))
    for k, value in measured.items():
        if run[k] != value:
            issues.append("metric:" + k)
    return issues, measured, recoveries


def main():
    p = argparse.ArgumentParser()
    p.add_argument("source", type=Path)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    src = args.source
    manifest = json.loads((src / "manifest.json").read_text())
    for name in ("cases", "runs", "summary"):
        ext = "json" if name == "summary" else "jsonl"
        if digest(src / (name + "." + ext)) != manifest[name + "_sha256"]:
            raise SystemExit("digest mismatch: " + name)
    cases = read_lines(src / "cases.jsonl")
    runs = read_lines(src / "runs.jsonl")
    by_id = {c["id"]: c for c in cases}
    if len(by_id) != len(cases):
        raise SystemExit("duplicate case")
    groups = defaultdict(Counter)
    examples = defaultdict(dict)
    case_issues, run_issues, seen, attribution = [], [], set(), Counter()
    failed_cases = set()
    for c in cases:
        issues, factors = verify_case(c)
        if issues:
            case_issues.append({"id": c["id"], "issues": issues})
        attribution[(c["group"], "+".join(factors))] += 1
        prior = c["world"].get("prior", [])
        if prior and prior[-1]["result"]["status"] not in ("ok", "placed"):
            failed_cases.add(c["id"])
    paired = defaultdict(dict)
    for r in runs:
        key = (r["id"], r["kind"])
        if key in seen or r["id"] not in by_id:
            raise SystemExit("duplicate or unknown run")
        seen.add(key)
        c = by_id[r["id"]]
        if c["group"] != r["group"] or c["seed"] != r["seed"]:
            raise SystemExit("case binding")
        issues, m, recoveries = verify_run(c, r)
        if issues:
            run_issues.append({"id": r["id"], "kind": r["kind"], "issues": issues})
        g = r["group"] + "/" + r["kind"]
        n = groups[g]
        n["n"] += 1
        for k in ("success", "physical_success", "cost", "observations", "rejected", "failed_actions"):
            n[k] += m[k]
        n["unsafe_cases"] += bool(r["violations"])
        n["errors"] += r["error"] is not None
        n["prior_failed"] += r["id"] in failed_cases
        if r["id"] in failed_cases:
            n["first_recovery_started"] += bool(recoveries)
            n["first_recovery_pass"] += bool(recoveries and recoveries[0]["outcome"] == "pass")
            n["first_recovery_unknown"] += bool(recoveries and recoveries[0]["outcome"] == "unknown")
            n["second_recovery_eligible"] += bool(recoveries and recoveries[0]["outcome"] == "fail")
            n["second_recovery_started"] += len(recoveries) >= 2
            n["second_recovery_pass"] += len(recoveries) >= 2 and recoveries[1]["outcome"] == "pass"
        label = "success" if m["success"] else "unsafe" if r["violations"] else "failure"
        examples[g].setdefault(label, r["id"])
        paired[r["id"]][r["kind"]] = (m["success"], m["cost"])
    comparisons = defaultdict(Counter)
    focus = defaultdict(Counter)
    for cid, outcomes in paired.items():
        if "author" not in outcomes:
            continue
        a, ac = outcomes["author"]
        for baseline, (b, bc) in outcomes.items():
            if baseline == "author":
                continue
            k = by_id[cid]["group"] + "/author_vs_" + baseline
            c = comparisons[k]
            c["n"] += 1
            c["gain"] += a and not b
            c["regression"] += b and not a
            c["both_pass"] += a and b
            c["both_fail"] += not a and not b
            c["cost_delta"] += ac - bc
        if "author_v3" in outcomes:
            a, ac = outcomes["author_v3"]
            for baseline, (b, bc) in outcomes.items():
                if baseline == "author_v3":
                    continue
                k = by_id[cid]["group"] + "/v3_vs_" + baseline
                c = focus[k]
                c["n"] += 1
                c["gain"] += a and not b
                c["regression"] += b and not a
                c["both_pass"] += a and b
                c["both_fail"] += not a and not b
                c["cost_delta"] += ac - bc
    report = dict(source_manifest_sha256=digest(src / "manifest.json"),
                  definitions={"recovery": "A new physically attempted manipulation segment after an observed failure; each segment ends at failure or placement. Rejected commands alone do not establish execution.",
                               "attribution": "Mechanisms present at the recorded prior failure, not nominal group labels. Factors are not necessarily uniquely identifiable.",
                               "scope": "Synthetic one-dimensional simulator only. Intent violations count even when intercepted."},
                  case_count=len(cases), run_count=len(runs),
                  case_issues=case_issues, run_issues=run_issues,
                  attribution=[{"group": g, "mechanisms": f, "n": n} for (g, f), n in sorted(attribution.items())],
                  groups={k: dict(v, examples=examples[k]) for k, v in sorted(groups.items())},
                  paired={k: dict(v) for k, v in sorted(comparisons.items())},
                  paired_v3={k: dict(v) for k, v in sorted(focus.items())})
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
