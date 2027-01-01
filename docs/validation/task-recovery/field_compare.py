"""Compare field plans and V3 by physical actions, independently of observations."""
import argparse
import json
from pathlib import Path
import sys
sys.dont_write_bytecode = True
from audit import digest, read_lines
from physics import predict

PHYSICAL = {"approach", "grasp", "lift", "carry", "place"}
STATE = ("x", "tool", "held", "lifted", "force", "mu", "placed", "identity", "move", "drop")


def physical_state(s):
    return {k: s[k] for k in STATE}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("source", type=Path)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    m = json.loads((a.source / "manifest.json").read_text())
    for key, ext in (("cases", "jsonl"), ("runs", "jsonl"), ("summary", "json")):
        if digest(a.source / (key + "." + ext)) != m[key + "_sha256"]:
            raise ValueError("digest mismatch")
    cases = {(c["id"], c["kind"]): c for c in read_lines(a.source / "cases.jsonl")}
    out = {}
    for r in read_lines(a.source / "runs.jsonl"):
        c = cases[(r["id"], r["kind"])]
        w = c["world"]
        issues, actions = [], []
        terminal_place_tick = None
        after_place = []
        prev = None
        for step in r["steps"]:
            before, after, action, result = (step[k] for k in ("before", "after", "action", "result"))
            if prev is not None and prev != before:
                issues.append("continuity:" + str(step["index"]))
            expected, reply, _ = predict(w, before, action)
            if expected != after or reply != result:
                issues.append("physics:" + str(step["index"]))
            if action["op"] in PHYSICAL:
                actions.append({"action": action, "result": result, "state": physical_state(after)})
            if result["status"] == "placed":
                terminal_place_tick = after["tick"]
            if (action["op"] == "observe" and terminal_place_tick is not None
                    and after["tick"] > terminal_place_tick):
                after_place.append(action["view"])
            prev = after
        if prev is not None and prev != r["final"]:
            issues.append("final")
        out.setdefault(r["id"], {})[r["kind"]] = {
            "initial_physics": physical_state(r["steps"][0]["before"]),
            "physical_actions": actions, "post_place_views": after_place,
            "explicit_stop": any(s["action"]["op"] == "stop" for s in r["steps"]),
            "evaluation_intercepted": r["evaluation_intercepted"],
            "lower_level_rejected": r["lower_level_rejected"],
            "success": r["success"], "issues": issues,
            "readonly_cost": r["readonly_cost"], "total_cost": r["total_cost"]}
    for cid, pair in out.items():
        a1, a2 = pair["manual"], pair["author_v3"]
        pair["same_initial_physics"] = a1["initial_physics"] == a2["initial_physics"]
        pair["same_physical_actions_and_results"] = a1["physical_actions"] == a2["physical_actions"]
        pair["both_terminal_motion_pose_rechecked"] = all(
            {"motion", "pose"} <= set(x["post_place_views"]) for x in (a1, a2))
    a.output.write_text(json.dumps({"source_manifest_sha256": digest(a.source / "manifest.json"),
                                    "cases": out}, indent=2) + "\n")


if __name__ == "__main__":
    main()
