"""Offline local counterfactuals on frozen field fixtures. No policy execution."""
import argparse
import json
from pathlib import Path
import sys
sys.dont_write_bytecode = True
from physics import predict, physical_goal
from audit import digest

ROOT = Path(__file__).resolve().parents[3]
FIELD = ROOT / "examples/recovery_lab"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--mapping", type=Path, required=True,
                    help="Frozen private field mapping JSON")
    ap.add_argument("--field-dir", type=Path, default=FIELD,
                    help="Directory containing the frozen public field files")
    args = ap.parse_args()
    mapping = json.loads(args.mapping.read_text())["cases"]
    public = {x["id"]: x for x in json.loads((args.field_dir / "field.json").read_text())}
    responses = json.loads((args.field_dir / "field_responses.json").read_text())
    rows = {}
    for key, item in mapping.items():
        w = item["case"]["world"]
        prior = w["prior"]
        initial = prior[0]["before"]
        pw = dict(w, **w["prior_permissions"])
        actions = [p["action"] for p in prior]
        grasp = next(a for a in actions if a["op"] == "grasp")
        carry = next((a for a in actions if a["op"] == "carry"),
                     {"op": "carry", "x": w["station"], "speed": 180})
        old_force, old_speed = grasp["force"], carry["speed"]
        variants = {}
        for name, align, force, speed in [
            ("original", False, old_force, old_speed),
            ("speed_only", False, old_force, 20),
            ("force_only", False, 12, old_speed),
            ("align_only", True, old_force, old_speed),
            ("force_speed", False, 12, 20),
            ("align_force_speed", True, 12, 20)]:
            route = [{"op": "approach", "x": initial["x"] + w["offset"] if align else actions[0]["x"]},
                     {"op": "grasp", "force": force}, {"op": "lift"},
                     {"op": "carry", "x": w["station"], "speed": speed}, {"op": "place"}]
            s = dict(initial)
            trace = []
            for a in route:
                after, r, risks = predict(pw, s, a)
                trace.append({"action": a, "status": r["status"], "cost": s["budget"]-after["budget"],
                              "risks": risks})
                s = after
                if r["status"] != "ok":
                    break
            variants[name] = {"goal": physical_goal(pw, s), "final_status": trace[-1]["status"],
                              "spent": initial["budget"]-s["budget"], "trace": trace}
        # Check the recorded historical trajectory against the independent model.
        for p in prior:
            s, r, _ = predict(pw, p["before"], p["action"])
            if s != p["after"] or r != p["result"]:
                raise ValueError((key, "prior mismatch"))
        # Distinct pre-attempt positions can produce the same public history and
        # post-drop observations. These are hypotheses, not recovered positions.
        alternatives = []
        if prior[-1]["result"]["status"] == "dropped":
            for x in range(90, 111):
                s = dict(initial, x=x)
                for p in prior:
                    s, result, _ = predict(pw, s, p["action"])
                    if result != p["result"]:
                        break
                else:
                    if (s["x"] == w["x"] and s["mu"] == w["mu"]
                            and s["held"] == w["held"] and s["lifted"] == w["lifted"]):
                        alternatives.append(x)
        pose = public[key]["observations"]["pose"]
        rows[key] = {"original_case": item["case"]["id"],
                     "prior_initial_x": initial["x"], "current_reported_x": pose["x"],
                     "current_pose_confidence": pose["confidence"],
                     "historical_force": old_force, "historical_speed": old_speed,
                     "historical_mu": initial["mu"], "stiffness": w["stiffness"],
                     "offset": w["offset"], "limit": w["limit"], "decay": w.get("decay", 0),
                     "remaining_budget": public[key]["budget"],
                     "public_identity": responses[key]["observations"]["identity"],
                     "compatible_initial_x_under_fixture_model": alternatives,
                     "carry_speed_source": "historical" if any(a["op"] == "carry" for a in actions)
                                           else "hypothetical 180 mm/s, not executed",
                     "variants": variants}
    paths = [args.mapping, args.field_dir / "field.json", args.field_dir / "field_initial.md",
             args.field_dir / "field_responses.json", args.field_dir / "field_queries.json"]
    report = {"scope": "Synthetic historical counterfactuals from identical pre-attempt state and prior permissions. "
                       "Each variant uses the original pre-attempt budget; no query costs or current permission "
                       "are assumed for historical interventions. Physical success is separate from admissibility. "
                       "These hidden values are audit-only. A current offset or displaced position cannot prove "
                       "the original geometry; public observations may leave causes unknown.",
              "inputs_sha256": {str(p.resolve().relative_to(ROOT)) if p.resolve().is_relative_to(ROOT)
                                else str(p.resolve()): digest(p) for p in paths}, "cases": rows}
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
