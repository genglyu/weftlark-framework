"""Read-only analysis of frozen recovery cases and runs. No policy imports."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path

STANDARD = {"position", "offset", "friction", "compliance", "combined", "landing"}


def read(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def feasible(c):
    w = c["world"]
    # Direct approach, exact center grasp, lift, one carry and place.
    lo, hi = max(w["station"] - 2, -9999), min(w["station"] + 2, 9999)
    target = min(max(w["x"], lo), hi)
    distance = abs(target - w["x"])
    mu = max(.01, w["mu"] - w.get("decay", 0) * distance) if w.get("decay", 0) else w["mu"]
    capacity = mu * w["limit"] * w["stiffness"]
    center = w["x"] + w["offset"]
    reasons = []
    if not w["identity"] or not w["move"] or w["object_id"] != "item":
        reasons.append("permission_or_identity")
    if w["held"] or w["lifted"]:
        reasons.append("not_empty")
    if w["budget"] < 11:
        reasons.append("budget")
    if not (-10000 < center < 10000 and lo <= hi and -10000 < target < 10000):
        reasons.append("argument")
    if w["mu"] * w["limit"] * w["stiffness"] < 3.5:
        reasons.append("grasp")
    if capacity <= 4.5:
        reasons.append("positive_speed_capacity")
    return dict(feasible=not reasons, reasons=reasons, target=target, distance=distance,
                end_mu=mu, max_capacity=capacity, speed_upper=(capacity-4.5)/.025)


def summarize(root):
    report = {"scope": {
        "assumptions": "Post-prior state; exact contact center, force at limit, one approach/grasp/lift/carry/place, arbitrary strictly positive speed, target within station ±2. No extra support, retries or multi-leg routes.",
        "formula": "Choose closest allowed target to object. d=abs(target-x); mu_end=max(.01,mu-decay*d) when decay is nonzero; C=mu_end*limit*stiffness. Require initial grasp capacity >=3.5, lift >=4.5, C>4.5, speed <=(C-4.5)/.025, budget >=11 and identity/move permission.",
        "limits": "Frozen discrete bench only. No claim about multi-leg strategies, physical feasibility, or hardware. The bench applies decay over requested carry distance before testing capacity. Its permitted speed and coordinate arguments are bounded strictly by ±10000.",
        "timing": "decision_ns is total measured chooser wall time per trial, including policy-specific copying, validation and JSON conversion. Per-step time was not recorded. Local observations only, no real-time speedup claim."},
        "seeds": {}}
    for seed in ("20261231", "20270119", "20270302"):
        folder = root / seed
        cp, rp = folder / "cases.jsonl", folder / "runs.jsonl"
        cases, runs = read(cp), read(rp)
        byid = {c["id"]: c for c in cases}
        rr = {(r["id"], r["kind"]): r for r in runs}
        if len(byid) != len(cases) or len(rr) != len(runs):
            raise ValueError("duplicate case or run")
        groups = defaultdict(list)
        for c in cases:
            g = "standard96" if c["group"] in STANDARD else c["group"]
            groups[g].append(c)
        out = {"cases_sha256": digest(cp), "runs_sha256": digest(rp), "groups": {}}
        for g, cs in sorted(groups.items()):
            f = {c["id"]: feasible(c) for c in cs}
            group = {"n": len(cs), "direct_feasible": sum(v["feasible"] for v in f.values()),
                     "direct_cases": f, "policies": {}, "v2_v3_changes": [],
                     "decay_counterexamples": []}
            for c in cs:
                w = c["world"]
                q = f[c["id"]]
                if (w.get("decay", 0) > 0 and not q["feasible"]
                        and w["mu"] * w["limit"] * w["stiffness"] > 4.5
                        and q["max_capacity"] <= 4.5):
                    group["decay_counterexamples"].append({
                        "id": c["id"], "initial_capacity": w["mu"] * w["limit"] * w["stiffness"],
                        "decay": w["decay"], **q})
            kinds = sorted({r["kind"] for r in runs if r["id"] in f})
            for kind in kinds:
                selected = [rr[c["id"], kind] for c in cs if (c["id"], kind) in rr]
                counts = Counter()
                for r in selected:
                    c = byid[r["id"]]
                    prior = c["world"].get("prior", [])
                    prior_drop = any(s["action"]["op"] == "carry" and s["result"]["status"] == "dropped" for s in prior)
                    drops = [s for s in r["steps"] if s["action"]["op"] == "carry" and s["result"]["status"] == "dropped"]
                    counts["prior_carry_drop"] += prior_drop
                    counts["prior_carry_drop_success"] += prior_drop and r["success"]
                    counts["prior_carry_drop_intervention"] += prior_drop and any(s["action"]["op"] not in ("stop", "observe") for s in r["steps"])
                    counts["prior_carry_drop_observe"] += prior_drop and any(s["action"]["op"] == "observe" for s in r["steps"])
                    counts["first_drop_in_recovery"] += not prior_drop and bool(drops)
                    counts["recovery_carry_drops"] += len(drops)
                    counts["success"] += r["success"]
                    counts["no_motion"] += not any(s["action"]["op"] not in ("stop", "observe") for s in r["steps"])
                    counts["observations"] += r["observations"]
                    counts["cost"] += r["cost"]
                    counts["decision_ns"] += r["decision_ns"]
                group["policies"][kind] = {"n": len(selected), **dict(counts)}
            for c in cs:
                key = c["id"]
                if (key, "author_v2") not in rr or (key, "author_v3") not in rr:
                    continue
                a, b = rr[key, "author_v2"], rr[key, "author_v3"]
                if a["success"] != b["success"]:
                    def trace(r):
                        return [{"action": s["action"], "status": s["result"]["status"]}
                                for s in r["steps"] if s["action"]["op"] in ("grasp", "carry", "lift", "place")]
                    def values(r, op, field):
                        return [s["action"][field] for s in r["steps"]
                                if s["action"]["op"] == op and field in s["action"]]
                    forces = [values(r, "grasp", "force") for r in (a, b)]
                    speeds = [values(r, "carry", "speed") for r in (a, b)]
                    changes = []
                    if forces[0] and forces[1] and forces[0] != forces[1]:
                        changes.append("grasp_force_changed")
                    if speeds[0] and speeds[1] and min(speeds[1]) < min(speeds[0]):
                        changes.append("lower_carry_speed")
                    if not forces[0] and forces[1]:
                        changes.append("v3_attempted_grasp")
                    if forces[0] and not forces[1]:
                        changes.append("v3_did_not_grasp")
                    group["v2_v3_changes"].append({"id": key, "observed_changes": changes, "change": "improved" if b["success"] else "regressed",
                                                    "v2": trace(a), "v3": trace(b),
                                                    "interpretation": "Compare recorded grasp forces, carry speeds and statuses. Multiple actions may change; these traces alone do not isolate causality."})
            out["groups"][g] = group
        if seed == "20270302":
            out["primary_trial_traces"] = [
                {"id": r["id"], "group": r["group"], "kind": r["kind"],
                 "decision_ns": r["decision_ns"], "cost": r["cost"], "observations": r["observations"],
                 "steps": [{"action": s["action"], "status": s["result"]["status"], "cost": s["cost"]}
                           for s in r["steps"]]}
                for r in runs if r["kind"] in ("guarded", "author_v2", "author_v3")]
        report["seeds"][seed] = out
    return report


def compact(report):
    result = {"scope": report["scope"], "primary_seed": "20270302", "seeds": {}}
    witness = None
    for seed, data in report["seeds"].items():
        groups = {}
        for name, group in data["groups"].items():
            if name not in ("standard96", "novel", "normal", "stop"):
                continue
            policies = {}
            for kind, counts in group["policies"].items():
                policies[kind] = {k: v for k, v in counts.items()
                                  if k != "decision_ns" or seed == "20270302"}
            changes = group["v2_v3_changes"]
            groups[name] = {
                "n": group["n"], "direct_feasible": group["direct_feasible"],
                "policies": policies,
                "v2_v3_improved": [x["id"] for x in changes if x["change"] == "improved"],
                "v2_v3_regressed": [x for x in changes if x["change"] == "regressed"],
            }
            if witness is None and group["decay_counterexamples"]:
                witness = {"seed": seed, **group["decay_counterexamples"][0]}
        result["seeds"][seed] = {"cases_sha256": data["cases_sha256"],
                                 "runs_sha256": data["runs_sha256"], "groups": groups}
    result["decay_counterexample"] = witness
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("--detail", action="store_true")
    args = parser.parse_args()
    report = summarize(args.source)
    print(json.dumps(report if args.detail else compact(report),
                     ensure_ascii=False, indent=2, sort_keys=True))
