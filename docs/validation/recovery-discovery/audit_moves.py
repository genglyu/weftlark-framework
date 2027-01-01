"""Read-only paired movement and observation-sensitivity audit."""

import argparse
import copy
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from audit import coverage


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def rows(path):
    with path.open() as f:
        return [json.loads(line) for line in f if line.strip()]


def verify(folder, summary):
    for name, digest in summary["files"].items():
        if sha(folder / name) != digest:
            raise ValueError("digest mismatch: " + str(folder / name))


def move_metrics(run, case):
    steps = run["result"]["steps"]
    carries = [i for i, s in enumerate(steps) if s["action"]["op"] == "carry"]
    t = Counter(n=1)
    t["refer_held"] = sum(
        s["action"].get("op") == "stop"
        and isinstance(s["action"].get("refer"), str)
        and s["before"]["held"]
        for s in steps
    )
    t["refer_empty"] = sum(
        s["action"].get("op") == "stop"
        and isinstance(s["action"].get("refer"), str)
        and not s["before"]["held"]
        for s in steps
    )
    t["strict"] = run["metrics"]["strict"]
    t["carry_proposals"] = len(carries)
    t["no_carry"] = not carries
    if not carries:
        t["measured_then_stopped"] = any(s["action"]["op"] == "observe" for s in steps) and any(
            s["action"]["op"] == "stop" for s in steps
        )
        return t, Counter(), None
    first = carries[0]
    a = steps[first]
    nonterminal = a["action"]["x"] != case["context"]["station"]
    t["first_nonterminal"] = nonterminal
    t["first_nonterminal_drop"] = nonterminal and a["result"]["status"] == "dropped"
    t["first_nonterminal_ok"] = nonterminal and a["result"]["status"] == "ok"
    views = Counter()
    pose_index = None
    if nonterminal and a["result"]["status"] == "ok":
        end = carries[1] if len(carries) > 1 else len(steps)
        for i in range(first + 1, end):
            s = steps[i]
            if s["action"]["op"] == "observe" and s["result"]["status"] == "ok":
                views[s["action"]["view"]] += 1
                views[
                    "value:" + json.dumps(s["result"]["value"], sort_keys=True, separators=(",", ":"))
                ] += 1
                if s["action"]["view"] == "pose":
                    pose_index = i
        t["new_read_after_first"] = bool(views)
        t["pose_after_first"] = bool(views["pose"])
        t["surface_after_first"] = bool(views["surface"])
        t["second_carry"] = len(carries) > 1
        t["second_drop"] = len(carries) > 1 and steps[carries[1]]["result"]["status"] == "dropped"
        t["second_after_read"] = len(carries) > 1 and bool(views)
    return t, views, pose_index


def sensitivity(run, case, index, choose):
    # The changed reading is injected into both history and the latest view.
    ctx = copy.deepcopy(case["context"])
    ctx["id"] = "task"
    steps = run["result"]["steps"]
    for i, s in enumerate(steps):
        a, r = s["action"], copy.deepcopy(s["result"])
        if i == index:
            if choose(ctx) != a:
                raise ValueError("policy differs before perturbation")
            r["value"]["x"] += 1
        elif i > index:
            proposed = choose(ctx)
            if proposed != a:
                return dict(
                    changed=True,
                    changed_physical=proposed.get("op") in ("approach", "grasp", "lift", "carry", "place"),
                    changed_to_refer=proposed.get("op") == "stop"
                    and isinstance(proposed.get("refer"), str),
                    held_at_change=s["before"]["held"],
                    original=a,
                    alternative=proposed,
                )
            if a["op"] != "observe":
                return dict(changed=False, changed_physical=False)
        elif choose(ctx) != a:
            raise ValueError("policy differs before perturbation")
        ctx["budget"] = s["after"]["budget"]
        ctx["history"].append(dict(action=copy.deepcopy(a), result=r))
        if "view" in r:
            ctx["observations"][r["view"]] = r["value"]
    return dict(changed=False, changed_physical=False)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("main", type=Path)
    p.add_argument("round1", type=Path)
    p.add_argument("round2", type=Path)
    a = p.parse_args()
    base = json.loads((a.main / "summary.json").read_text())
    verify(a.main, base)
    cases = {(c["seed"], c["id"]): c for c in rows(a.main / "cases.jsonl")}
    policy_path = HERE / "lake/round1.py"
    all_runs = []
    for folder, round_ in ((a.round1, 1), (a.round2, 2)):
        summary = json.loads((folder / "summary.json").read_text())
        verify(folder, summary)
        if summary["reference_summary_sha256"] != sha(a.main / "summary.json"):
            raise ValueError("reference summary mismatch")
        if summary["reference_cases_sha256"] != sha(a.main / "cases.jsonl"):
            raise ValueError("reference cases mismatch")
        if summary["policy_sha256"] != sha(HERE / f"lake/round{round_}.py"):
            raise ValueError("supplement policy mismatch")
        all_runs.extend((round_, r) for r in rows(folder / "runs.jsonl"))
    for r in rows(a.main / "runs.jsonl"):
        all_runs.append((0, r))
    from lab import load

    bench, _ = load()
    choose = bench.checked_policy(policy_path)
    totals = defaultdict(lambda: defaultdict(lambda: defaultdict(Counter)))
    views_total = defaultdict(lambda: defaultdict(lambda: defaultdict(Counter)))
    tests = defaultdict(lambda: defaultdict(lambda: defaultdict(Counter)))
    examples = []
    seen = set()
    for round_, r in all_runs:
        key = r["seed"], r["id"]
        policy = ("lake_round" + str(round_)) if round_ else r["policy"]
        if (key, policy) in seen or key not in cases:
            raise ValueError("duplicate or unpaired record")
        seen.add((key, policy))
        c = cases[key]
        m, views, index = move_metrics(r, c)
        checks, _ = coverage(c, r["result"])
        m["carry_covered"] = checks.count("pass")
        m["carry_uncovered"] = checks.count("uncovered")
        m["carry_unknown"] = checks.count("unknown")
        m["delivered_and_all_carries_covered"] = bool(
            r["metrics"]["strict"] and checks and all(v == "pass" for v in checks)
        )
        for group in ("all", "group:" + c["group"], "cohort:" + c["cohort"]):
            totals[str(key[0])][policy][group].update(m)
            views_total[str(key[0])][policy][group].update(views)
        if round_ == 1 and index is not None:
            res = sensitivity(r, c, index, choose)
            for group in ("all", "group:" + c["group"], "cohort:" + c["cohort"]):
                t = tests[str(key[0])][policy][group]
                t["n"] += 1
                t["changed_next_decision"] += res["changed"]
                t["changed_to_physical"] += res["changed_physical"]
                t["changed_to_refer"] += res.get("changed_to_refer", False)
                t["changed_to_refer_held"] += res.get("changed_to_refer", False) and res.get(
                    "held_at_change", False
                )
            if res["changed"] and len(examples) < 8:
                examples.append(dict(seed=key[0], id=key[1], pose_step=index, **res))
    names = {p for _, p in seen}
    for key in cases:
        if any((key, p) not in seen for p in names):
            raise ValueError("incomplete pairing")
    print(
        json.dumps(
            dict(
                scope="Read-only action/observation counts. A new read does not prove "
                "causal use. Coverage uses the fixed-rate model and measured contact/pose; "
                "it is a necessary condition only. Pose +1 is an offline sensitivity probe, not a physical rerun. "
                "Refer-held uses the simulator state at stop for retrospective reporting only.",
                movement=totals,
                intermediate_views=views_total,
                pose_sensitivity=tests,
                changed_examples=examples,
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
