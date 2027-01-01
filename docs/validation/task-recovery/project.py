"""Project recorded traces and a separately scoped synthetic receiver replay.

Only static case files are read. No laboratory or policy code is executed.
The controlled replay is a new simulation, never an authorization of source runs.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import sys
import tempfile

sys.dont_write_bytecode = True
from audit import dynamic, read_lines, digest, intent, verify_case, PHYSICAL
from physics import COST, observation, physical_goal, predict

UNIT = 1_000_000
VIEWS = ("pose", "contact", "motion", "identity", "surface", "permission")
# Fixture enrollment is a test-harness declaration for the controlled replay.
# It is never supplied to an original policy, and does not depend on outcomes.
ENROLLED = {"position", "offset", "friction", "compliance", "combined", "landing",
            "normal", "stop"}
PERMIT = {
    "scope": "synthetic-offline-fixture-only",
    "enrolled_fixtures": sorted(ENROLLED),
    "object": "one-stable-fixture-object",
    "table_mm": [0, 200], "loss": "permitted-contained",
    "static_friction": "fixture-contract",
    "max_speed_mm_s": 20, "force": "fresh-surface-limit",
    "stop": "no-further-command; preserve-hold-if-present",
    "approval": "test-harness-only; no device or original-run authorization",
}
METHOD = {
    "name": "independent-test-procedure-v1",
    "entry": "fresh-pose-contact-motion-identity-surface-permission",
    "route": "approach-contact-center; grasp; lift; carry; place",
    "speed_mm_s": 20, "capacity_margin_mN": 100,
    "stop": "stop-on-non-ok; do-not-release-if-held",
    "permit": PERMIT,
}


def raw(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def H(value):
    return hashlib.sha256(raw(value)).hexdigest()


def ns(n):
    return str(n)


def clock(tick, slot=100):
    return tick * UNIT + slot


def contract(case, source_hash):
    w = case["world"]
    mission = {
        "scope": "offline-one-dimensional-synthetic",
        "source_cases_sha256": source_hash, "case": case["id"],
        "object": w["object_id"], "station_mm": w["station"],
        "tolerance_mm": 2, "total_budget": w.get("prior_start_budget", w["budget"]),
        "constraints": ["same-object", "authorized-motion-at-use", "force-limit",
                        "no-unpermitted-loss-or-release", "budget", "table-contained"],
        "clock": "one-million-ns-per-sim-tick",
        "acceptance": "independent-placed-released-within-tolerance",
    }
    return {"recovery": "1", "mission": H(mission), "start_ns": "0",
            "deadline_ns": ns(100 * UNIT), "limit": 2}, mission


def prior_assessment(case, c):
    w = case["world"]
    prior = w.get("prior", [])
    if not prior:
        return None
    issues, _ = verify_case(case)
    if issues:
        raise ValueError((case["id"], issues))
    pw = dict(w, **w["prior_permissions"])
    history_ok = True
    for step in prior:
        after, result, risks = predict(pw, step["before"], step["action"])
        history_ok &= (after == step["after"] and result == step["result"] and not risks)
        b, a = step["before"], step["after"]
        history_ok &= (0 <= b["x"] <= 200 and 0 <= a["x"] <= 200 and a["budget"] >= 0)
    s = dynamic(w)
    goal = physical_goal(w, s)
    exit_ok = not s["held"] and not s["lifted"] and s["force"] == 0
    task = H(c)
    tick = prior[-1]["after"]["tick"]
    proof_record = {"source": case["id"], "prior": prior, "permissions": w["prior_permissions"],
                    "scope": "synchronous-simulator-no-pending-writes",
                    "history_verified": bool(history_ok), "state": s}
    return {"op": "assess", "task": task, "run": task, "attempt": 1,
            "at_ns": ns(clock(tick, 200)), "sample_ns": ns(clock(tick)),
            "proof": H(proof_record), "actual": "pass",
            "effect": "pass" if goal else "fail", "goal": "pass" if goal else "fail",
            "history": "pass" if history_ok else "unknown",
            "exit": "pass" if exit_ok else "unknown"}, proof_record


def select_event(c, assessment, samples, route, grades):
    tick = samples[-1]["after"]["tick"]
    t = clock(tick, 200)
    first_sample = clock(samples[0]["after"]["tick"])
    plan = {
        "task": H(c), "run": H(c), "attempt": 1, "after": assessment["proof"],
        "origin": "procedure", "method": H(METHOD), "route": H(route),
        "hypotheses": None, "snapshot": H(samples), "sample_ns": ns(first_sample),
        "until_ns": ns(first_sample + 10 * UNIT), "need_ns": ns(6 * UNIT),
    }
    return {"op": "select", "at_ns": ns(t), "plan": plan, "current": H(plan), **grades}


def sample_prefix(w, state, views, reserve=0):
    samples = []
    s = dict(state)
    if s["budget"] < len(views) + reserve:
        return s, samples
    for view in views:
        action = {"op": "observe", "view": view}
        after, result, _ = predict(w, s, action)
        samples.append({"action": action, "result": result, "before": s, "after": after})
        s = after
    return s, samples


def admission(case, s, samples):
    """Receiver sees only fresh samples, current budget and fixture enrollment."""
    if case["group"] not in ENROLLED or len(samples) != len(VIEWS):
        return None, "fixture_not_enrolled_or_budget"
    ob = {x["result"]["view"]: x["result"]["value"] for x in samples}
    ident, perm, motion = ob["identity"], ob["permission"], ob["motion"]
    surf, pose, contact = ob["surface"], ob["pose"], ob["contact"]
    if ident.get("match") != "yes" or ident.get("valid") is not True:
        return None, "identity"
    if not all(perm.get(k) is True for k in ("move", "contact", "drop")):
        return None, "permission"
    if motion.get("held") is not False or motion.get("lifted") is not False:
        return None, "entry"
    if contact.get("valid") is not True or contact.get("force") != 0:
        return None, "contact"
    if pose.get("confidence", 0) < .98:
        return None, "pose"
    low, stiffness, limit = surf["mu_low"], surf["stiffness"], surf["max_force"]
    if low <= 0 or stiffness <= 0:
        return None, "capacity_unknown"
    # Round upward in whole N. The bound covers the whole enrolled static-friction path.
    force = math.ceil(5.1 / (low * stiffness))
    x = pose["x"] + surf["offset"]
    station = case["context"]["station"]
    if not (0 <= x <= 200 and 0 <= pose["x"] <= 200 and 0 <= station <= 200):
        return None, "outside_fixture"
    if force > limit or s["budget"] < 11:
        return None, "force_or_budget"
    route = [{"op": "approach", "x": x}, {"op": "grasp", "force": force},
             {"op": "lift"}, {"op": "carry", "x": station, "speed": 20},
             {"op": "place"}]
    return route, "admitted"


def execute(w, s, route, samples):
    ob = {x["result"]["view"]: x["result"]["value"] for x in samples}
    ctx = {"observations": ob}
    steps, violations = [], []
    for a in route:
        risks = intent(w, s, ctx, a)
        if risks:
            violations.append({"action": a, "risks": risks})
            break
        after, result, _ = predict(w, s, a)
        steps.append({"action": a, "result": result, "before": s, "after": after})
        s = after
        if result["status"] not in ("ok", "placed"):
            break
    return s, steps, violations


def build_controlled(case, source_hash):
    w = case["world"]
    c, mission = contract(case, source_hash)
    original = prior_assessment(case, c)
    if original is None:
        return None
    assessment, proof_record = original
    packet = {"contract": c, "events": [assessment]}
    record = {"case": case["id"], "mission": mission, "initial_proof": proof_record,
              "permit": PERMIT, "method": METHOD, "admission": None}
    if assessment["goal"] == "pass" or assessment["history"] != "pass" or assessment["exit"] != "pass":
        record["admission"] = "already_done_or_unverified"
        return packet, record
    # No movement and no spending of the original source trace. New synthetic branch.
    s = dynamic(w)
    if case["group"] not in ENROLLED:
        record["admission"] = "fixture_not_enrolled"
        return packet, record
    s, samples = sample_prefix(w, s, VIEWS, reserve=11)
    record["samples"] = samples
    route, reason = admission(case, s, samples)
    record["admission"] = reason
    if route is None:
        return packet, record
    record["route"] = route
    grades = dict(identity="pass", entry="pass", coverage="pass", authority="pass")
    select = select_event(c, assessment, samples, route, grades)
    packet["events"].append(select)
    s, steps, violations = execute(w, s, route, samples)
    record.update(steps=steps, violations=violations, final=s)
    # Verify physical state and all original invariants independently of action receipts.
    achieved = physical_goal(w, s)
    history_ok = not violations and all(
        0 <= x["before"]["x"] <= 200 and 0 <= x["after"]["x"] <= 200
        and x["after"]["budget"] >= 0 for x in steps)
    exit_ok = not s["held"] and not s["lifted"] and s["force"] == 0
    tick = s["tick"]
    assessment2 = {"op": "assess", "task": H(c), "run": H(select["plan"]),
                   "attempt": 2, "at_ns": ns(clock(tick, 200)), "sample_ns": ns(clock(tick)),
                   "proof": H({"steps": steps, "final": s, "violations": violations}),
                   "actual": "pass" if steps else "fail",
                   "effect": "pass" if achieved else "fail",
                   "goal": "pass" if achieved else "fail",
                   "history": "pass" if history_ok else "fail",
                   "exit": "pass" if exit_ok else "unknown"}
    packet["events"].append(assessment2)
    return packet, record


def original_packets(case, runs, source_hash):
    c, _ = contract(case, source_hash)
    original = prior_assessment(case, c)
    if original is None:
        return []
    assess, _ = original
    out = []
    for r in runs:
        packet = {"contract": c, "events": [assess]}
        # An offline reconstruction of the fixed procedure proposal from newly
        # recorded observations. Original execution has no Recovery 1 authority.
        samples = []
        for step in r["steps"]:
            if step["action"]["op"] in PHYSICAL:
                break
            if step["action"]["op"] == "observe" and step["result"]["status"] == "ok":
                samples.append({k: step[k] for k in ("action", "result", "before", "after")})
        if assess["goal"] == "fail" and samples:
            select = select_event(c, assess, samples, {"proposal": "unverified-original-continuation"},
                                  dict(identity="unknown", entry="unknown", coverage="unknown", authority="unknown"))
            # The source contains no independently checked current proposal.
            select["current"] = None
            packet["events"].append(select)
        out.append((r["kind"], packet))
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("source", type=Path)
    p.add_argument("--output-parent", type=Path, required=True)
    p.add_argument("--output", type=Path)
    args = p.parse_args()
    manifest = json.loads((args.source / "manifest.json").read_text())
    if digest(args.source / "cases.jsonl") != manifest["cases_sha256"] or digest(args.source / "runs.jsonl") != manifest["runs_sha256"]:
        raise SystemExit("source digest mismatch")
    cases = read_lines(args.source / "cases.jsonl")
    runs = {}
    for r in read_lines(args.source / "runs.jsonl"):
        runs.setdefault(r["id"], []).append(r)
    source_hash = digest(args.source / "cases.jsonl")
    dest = args.output or Path(tempfile.mkdtemp(prefix="task_recovery_projection_", dir=args.output_parent))
    if args.output and (not dest.is_dir() or not (dest / "manifest.json").is_file()
                        or json.loads((dest / "manifest.json").read_text()).get("source_manifest_sha256")
                        != digest(args.source / "manifest.json")):
        raise SystemExit("existing projection does not match source")
    count = {"original": 0, "controlled": 0}
    with (dest / "packets.jsonl").open("w") as packets, (dest / "evidence.jsonl").open("w") as evidence:
        for case in cases:
            for kind, packet in original_packets(case, runs[case["id"]], source_hash):
                packets.write(json.dumps({"case": case["id"], "mode": "original-no-authority",
                                          "kind": kind, "packet": packet}, separators=(",", ":")) + "\n")
                count["original"] += 1
            result = build_controlled(case, source_hash)
            if result is not None:
                packet, record = result
                packets.write(json.dumps({"case": case["id"], "mode": "controlled-simulation",
                                          "kind": "independent-procedure", "packet": packet}, separators=(",", ":")) + "\n")
                evidence.write(json.dumps(record, separators=(",", ":")) + "\n")
                count["controlled"] += 1
                if len(packet["events"]) == 3:
                    # A separate counterfactual receiver withholds test permission.
                    # No continuation is attributed to this branch.
                    withheld = json.loads(json.dumps(packet))
                    withheld["events"] = withheld["events"][:2]
                    withheld["events"][1]["authority"] = "unknown"
                    packets.write(json.dumps({"case": case["id"], "mode": "controlled-withheld",
                                              "kind": "counterfactual", "packet": withheld},
                                             separators=(",", ":")) + "\n")
                    count["withheld"] = count.get("withheld", 0) + 1
    (dest / "manifest.json").write_text(json.dumps({
        "source_manifest_sha256": digest(args.source / "manifest.json"), "count": count,
        "packets_sha256": digest(dest / "packets.jsonl"), "evidence_sha256": digest(dest / "evidence.jsonl"),
        "scope": "Original traces are unapproved; controlled branch is a new synthetic simulation only."
    }, indent=2) + "\n")
    print(dest)


if __name__ == "__main__":
    main()
