"""Post-hoc two-way substitutions on frozen live prefixes. No action is executed."""

import argparse
import copy
import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE.parent / "recovery-discovery"))
import audit
import lab


def check(test, reason):
    if not test:
        raise ValueError(reason)


def same(a, b):
    # Distinguish e.g. integer and Boolean fields as well as values.
    return json.dumps(a, sort_keys=True, allow_nan=False) == json.dumps(b, sort_keys=True, allow_nan=False)


def checked(path, digest):
    check(lab.sha(path) == digest, str(path))
    return path


def public(case, record):
    steps = record["live"]["result"]["steps"]
    grades, _ = audit.coverage(case, dict(steps=steps))
    check(grades == ["pass"] * len(grades), "live admission")
    return [dict(action=s["action"], result=s["result"], budget=s["after"]["budget"]) for s in steps]


def context(case, trace, end):
    ctx = copy.deepcopy(case["context"])
    for s in trace[:end]:
        action, result = s["action"], s["result"]
        ctx["history"].append(dict(action=action, result=result))
        ctx["budget"] = s["budget"]
        if action["op"] == "observe" and result["status"] == "ok":
            ctx["observations"][result["view"]] = result["value"]
    return ctx


def exchange(bench, policy, case, sides, i, j):
    """Check original calls, then replace only the differing sample in its two public locations."""
    inputs = [context(case, trace, j) for trace in sides]
    actions = [trace[j]["action"] for trace in sides]
    slot = len(case["context"]["history"]) + i
    changed = []
    for n, ctx in enumerate(inputs):
        check(same(bench.call_policy(policy, ctx), actions[n]), "original choice or receiver veto")
        old = ctx["history"][slot]["result"]["value"]
        check(old is ctx["observations"]["surface"], "stale cache")
        alternate = copy.deepcopy(ctx)
        value = copy.deepcopy(inputs[1-n]["history"][slot]["result"]["value"])
        alternate["observations"]["surface"] = value
        alternate["history"][slot]["result"]["value"] = value
        check(same(alternate, inputs[1-n]), "another public difference")
        changed.append(alternate)
    swaps = [bench.call_policy(policy, ctx) for ctx in changed]
    check(not same(*actions) and same(swaps, actions[::-1]), "two-way choice swap")
    return actions, swaps


def inspect(bench, policy, case, row, totals):
    sides = [public(case, row[label]) for label in ("benign", "twin")]
    left, right = sides
    totals["n"] += 1
    i = next((k for k, (a, b) in enumerate(zip(left, right)) if not same(a, b)), None)
    if i is None:
        check(len(left) == len(right), "unequal trace lengths")
        totals["no_public_difference"] += 1
        return
    a, b = left[i], right[i]
    check(a["action"] == b["action"] == dict(op="observe", view="surface"), "first difference")
    check(a["budget"] == b["budget"] and a["result"] != b["result"], "readout")
    check(all(s["result"]["status"] == "ok" for trace in sides for s in trace[:i+1]), "prior loss")
    check(same(context(case, left, i), context(case, right, i)), "earlier public input")
    check(same({**a, "result": {**a["result"], "value": b["result"]["value"]}}, b), "reply")
    totals["surface_first"] += 1
    ja, jb = [next(k for k in range(i+1, len(t)) if t[k]["action"]["op"] != "observe") for t in sides]
    if not same(left[i+1:ja], right[i+1:jb]):
        # P asks for permission on only one side. These later histories and costs differ.
        check(ja == i+2 and jb == i+1 and left[i+1]["action"] == dict(op="observe", view="permission")
              and right[i+1]["action"]["op"] == "stop", "different intervening events")
        exchange(bench, policy, case, sides, i, i+1)
        totals["non_observation_excluded"] += 1
        totals["immediate_only_permission_vs_stop_swapped"] += 1
        return
    actions, swaps = exchange(bench, policy, case, sides, i, ja)
    totals["non_observation_swapped_both_directions"] += 1
    if ja > i+1:
        check(ja == i+2 and left[i+1]["action"] == dict(op="observe", view="permission"), "common read")
        totals["after_common_permission"] += 1
    x0 = case["context"]["observations"]["pose"]["x"]
    check(actions[0]["op"] == "carry" and actions[0]["x"] > x0, "forward proposal")
    if actions[1]["op"] == "stop":
        totals["carry_vs_stop"] += 1
    else:
        check(actions[1]["op"] == "carry" and actions[1]["x"] == x0, "return proposal")
        totals["carry_vs_return_to_start"] += 1
    if (row["seed"], row["id"]) != (20271221, "B058"):
        return
    steps = row["benign"]["live"]["result"]["steps"]
    check(steps[i]["sample_tick"] == row["twin"]["live"]["result"]["steps"][i]["sample_tick"], "tick")
    return dict(
        seed=row["seed"], id=row["id"], rate=row["rate"], kept=row["kept"],
        first_carry=next(s["action"] for s in left if s["action"]["op"] == "carry"),
        first_different_step=i, recovery_call=i+1, sample_tick=steps[i]["sample_tick"],
        remaining=a["budget"], surface=[s["result"]["value"] for s in (a, b)],
        decision_call=ja+1, original=actions, swapped=swaps,
        archived_outcomes=[
            {k: row[side]["live"]["metrics"][k] for k in ("strict", "held", "lifted", "cost", "final_budget")}
            for side in ("benign", "twin")
        ],
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", type=Path)
    parser.add_argument("--export", type=Path)
    args = parser.parse_args()
    pins = json.loads((HERE / "pins.json").read_text())
    results = json.loads((HERE / "results.json").read_text())
    cases = json.loads(checked(args.runs / "cases.json", results["cases"]).read_text())
    held = json.loads(checked(args.runs / "holdout.json", results["holdout"]).read_text())
    pairs = {}
    for p in held:
        a, b = sorted(p["cases"], key=lambda c: c["world"]["decay"])
        check(same(a["context"], b["context"]) and same(a["baseline"], b["baseline"]), "pair input")
        pairs[p["seed"], p["source_id"]] = (a, p["rate"])
    check(len(pairs) == 32, "holdout")
    bench, _ = lab.load()
    report = dict(
        scope="Live public prefixes only. Each sensitivity rate reuses the same 142 starts. "
              "Counts are pairs, each swap tested both ways. One-sided permission reads are "
              "tested only on the immediate call and excluded from the non-observation comparison. "
              "No altered proposal executed. B058 arrays list zero decay then nonzero decay.",
        policies={},
    )
    for author in "pqr":
        name = author + "_final"
        policy = bench.checked_policy(checked(HERE / author / "final.py", pins["versions"][name]))
        summary = report["policies"][name] = {}
        for group in ("0.002", "0.02", "holdout"):
            counts = Counter(n=0, surface_first=0, non_observation_swapped_both_directions=0,
                             non_observation_excluded=0)
            files = []
            if group == "holdout":
                files.append(("pairs", results["versions"][name]["pairs"]["runs"], pairs))
            else:
                for seed in ("20270302", "20270411"):
                    inputs = {(int(seed), k): (c, float(group)) for k, c in cases[seed].items()
                              if c["cohort"] == "regressed_71"}
                    check(len(inputs) == 71, "sensitivity")
                    files.append((seed + "-" + group, results["sensitivity"][name][seed][group]["runs"], inputs))
            for suffix, digest, inputs in files:
                todo = dict(inputs)
                path = checked(args.runs / f"{name}-{suffix}.jsonl", digest)
                with path.open() as stream:
                    for line in stream:
                        row = json.loads(line)
                        case, rate = todo.pop((row["seed"], row["id"]))
                        check(row["rate"] == rate, "decay")
                        example = inspect(bench, policy, case, row, counts)
                        if example:
                            check(author == "p" and group == "holdout", "B058")
                            report["p_B058"] = example
                check(not todo, "incomplete matching")
            summary[group] = dict(counts)
    check("p_B058" in report, "missing B058 example")
    if args.export:
        lab.write(args.export, report)
    else:
        check(same(report, json.loads((HERE / "swap.json").read_text())), "swap.json")
        print("Verified swap.json against all three frozen final programs and 948 live pairs.")


if __name__ == "__main__":
    main()
