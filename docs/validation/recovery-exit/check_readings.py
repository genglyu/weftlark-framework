"""Counterfactual calls only. Never simulate an action proposed on a changed signal."""

import argparse
import copy
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from exercise import HERE, OLD, check, lab, observations, read
from score_exit import AUTHORS, SEEDS


def advance(ctx, step):
    action, reply = step["action"], step["result"]
    ctx["history"].append(dict(action=action, result=reply))
    ctx["budget"] = step["after"]["budget"]
    if action["op"] == "observe" and reply["status"] == "ok":
        ctx["observations"][action["view"]] = reply["value"]


def alter(bench, fn, case, steps, view):
    placed = max(i for i, s in enumerate(steps) if s["result"]["status"] == "placed")
    last = max(i for i, s in enumerate(steps) if s["result"].get("view") == view)
    check(last > placed, True, "post-place observation")
    ctx = copy.deepcopy(case["context"])
    for step in steps[: last + 1]:
        advance(ctx, step)
    changed = copy.deepcopy(ctx)
    sample = changed["history"][-1]["result"]["value"]
    check(sample is changed["observations"][view], True, "matching last reading")
    if view == "motion":
        sample["held"] = True
        sample["lifted"] = True
    else:
        sample["x"] = case["context"]["station"] - 8
    # The unaltered calls must match. Reuse a later observation only when the
    # identical read was actually requested. End at first different proposal.
    for step in steps[last + 1 :]:
        planned = bench.call_policy(fn, ctx)
        check(planned, step["action"], "reconstruct terminal call")
        alt = bench.call_policy(fn, changed)
        if alt != planned:
            if alt["op"] == "stop":
                if alt.get("refer"):
                    return "changed_message" if planned.get("refer") else "asked"
                return "plain_stop"
            return "read" if alt["op"] == "observe" else "motion_proposed"
        if planned["op"] == "stop":
            return "unchanged_refer" if planned.get("refer") else "unchanged_stop"
        check(planned["op"], "observe", "same observations after release")
        advance(ctx, step)
        advance(changed, step)
    raise ValueError("no terminal call")


def replay(root):
    report = read(HERE / "results.json")
    pins = read(HERE / "pins.json")
    check(lab.sha(root / "cases.json"), report["cases"], "start catalogue")
    cases = read(root / "cases.json")
    bench, _ = lab.load()
    answer = {}
    for name in ("v3", *AUTHORS):
        src = OLD["v3"] if name == "v3" else HERE / name / "final.py"
        if name in AUTHORS:
            owner = pins["authors"][name]
            check(lab.sha(src), owner["rounds"][owner["chosen"]]["sha"], "frozen policy")
        fn = bench.checked_policy(src)
        version = report["versions"][name]
        path = root / (name + ".jsonl")
        check(lab.sha(path), version["runs"], "frozen trace")
        totals = {group: Counter() for group in ("original", "fresh", "regressed_71")}
        with path.open() as f:
            for line in f:
                r = json.loads(line)
                if not r["detail"]["new_delivery"]:
                    continue
                case = cases[str(r["seed"])][r["id"]]
                steps = r["live"]["result"]["steps"]
                if not all(observations(case, steps)):
                    continue
                by_view = {v: alter(bench, fn, case, steps, v) for v in ("motion", "pose")}
                out = Counter(n=1, both_asked=all(v == "asked" for v in by_view.values()))
                for view, value in by_view.items():
                    out[view + "_" + value] += 1
                totals["original" if r["seed"] in SEEDS else "fresh"].update(out)
                if r["cohort"] == "regressed_71":
                    totals["regressed_71"].update(out)
        for group in ("original", "fresh"):
            check(totals[group]["n"], version[group]["confirmed"], "double-reading population")
        answer[name] = totals
    return answer


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--export", type=Path)
    args = parser.parse_args()
    result = replay(args.directory)
    if args.export:
        lab.write(args.export, result)
    else:
        check(result, read(HERE / "readings.json"), "terminal decisions")
        print("Post-place reading substitutions verified.")
