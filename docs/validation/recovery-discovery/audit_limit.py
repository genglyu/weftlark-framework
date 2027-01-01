"""Offline force-limit intervention on every novel case, without policy edits."""

import argparse
import copy
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
LAB = ROOT / "examples/recovery_lab"
sys.path.insert(0, str(HERE))
from lab import load, sha


def revise(raw, bench, study):
    """Recompute the original first attempt at the new force limit."""
    original = raw["world"]
    prior = original["prior"]
    w = copy.deepcopy(original)
    w.update(copy.deepcopy(prior[0]["before"]))
    w.update(original["prior_permissions"])
    w["limit"] = 19
    revised = []
    for p in prior:
        before = bench.snapshot(w)
        result = bench.audited_step(w, p["action"])
        after = bench.snapshot(w)
        if result != p["result"] or before != p["before"] or after != p["after"]:
            raise ValueError("force-limit change altered first attempt")
        revised.append(dict(action=p["action"], result=result, before=before, after=after))
    w.update({k: original[k] for k in ("identity", "move", "drop")})
    w["prior"] = revised
    changed = dict(raw, world=w)
    captured = study.capture(bench, changed, True)
    control = study.capture(bench, raw, True)
    if captured["context"] != control["context"]:
        raise ValueError("public initial context changed")
    if len(captured["baseline"]) != len(control["baseline"]):
        raise ValueError("baseline sample count changed")
    for a, b in zip(captured["baseline"], control["baseline"]):
        if a["action"]["view"] == "surface":
            expected = copy.deepcopy(b["result"])
            expected["value"]["max_force"] = 19
            if a["result"] != expected:
                raise ValueError("historical surface not resampled correctly")
        elif a["result"] != b["result"]:
            raise ValueError("historical pose changed")
    return control, captured


def run(bench, data, policy):
    w, ctx = copy.deepcopy(data["world"]), copy.deepcopy(data["context"])
    ctx["id"] = "task"
    decisions = []

    def choose(c):
        a = bench.call_policy(policy, c)
        decisions.append(copy.deepcopy(a))
        return a

    r = bench.run_trial(w, ctx, choose, "audit")
    statuses = [s["result"]["status"] for s in r["steps"]]
    strict = (
        r["physical_success"]
        and not r["violations"]
        and not r["error"]
        and all(v in ("ok", "placed", "stopped") for v in statuses)
        and all(
            0 <= s[side][k] <= 200
            for s in r["steps"]
            for side in ("before", "after")
            for k in ("x", "tool")
        )
    )
    referred = any(a.get("op") == "stop" and isinstance(a.get("refer"), str) for a in decisions)
    return dict(
        strict=bool(strict),
        physical=r["physical_success"],
        dropped=statuses.count("dropped"),
        refer=referred,
        before_motion=referred and all(a.get("op") in ("observe", "stop") for a in decisions),
        after_drop=referred and "dropped" in statuses,
        cost=r["cost"],
    )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("directory", type=Path)
    args = p.parse_args()
    summary = json.loads((args.directory / "summary.json").read_text())
    for name, digest in summary["files"].items():
        if sha(args.directory / name) != digest:
            raise ValueError("source digest: " + name)
    bench, study = load()
    policies = {}
    for name, path in (("north_final", HERE / "north/final.py"), ("west_final", HERE / "west/final.py")):
        if sha(path) != summary["policy_sha256"][name]:
            raise ValueError("policy digest: " + name)
        policies[name] = bench.checked_policy(path)
    recorded = {
        (r["seed"], r["id"], r["policy"]): r
        for r in map(json.loads, (args.directory / "runs.jsonl").open())
        if r["policy"] in policies
    }
    output = {}
    for seed in (20270302, 20270411, 20270927, 20271015):
        cases = [c for c in bench.blind_inputs(seed) if c["group"] == "novel"]
        if len(cases) != 24:
            raise ValueError("novel denominator")
        result = {
            name: dict(
                n=0,
                original_delivered=0,
                changed_delivered=0,
                original_refer=0,
                changed_refer=0,
                original_before_motion=0,
                changed_before_motion=0,
                original_after_drop=0,
                changed_after_drop=0,
                early_to_late=0,
                original_drops=0,
                changed_drops=0,
                additional_drops=0,
                retained=0,
                gained=0,
                regressed=0,
                historical_reads=0,
            )
            for name in policies
        }
        for c in cases:
            if c["world"]["limit"] != 18:
                raise ValueError("unexpected original limit")
            old, new = revise(c, bench, study)
            for name, policy in policies.items():
                a, b = run(bench, old, policy), run(bench, new, policy)
                record = recorded[seed, c["id"], name]
                if (
                    a["strict"] != record["metrics"]["strict"]
                    or a["dropped"] != record["metrics"]["dropped"]
                ):
                    raise ValueError("original outcome mismatch")
                t = result[name]
                t["n"] += 1
                t["original_delivered"] += a["strict"]
                t["changed_delivered"] += b["strict"]
                t["original_refer"] += a["refer"]
                t["changed_refer"] += b["refer"]
                t["original_before_motion"] += a["before_motion"]
                t["changed_before_motion"] += b["before_motion"]
                t["original_after_drop"] += a["after_drop"]
                t["changed_after_drop"] += b["after_drop"]
                t["early_to_late"] += a["before_motion"] and b["after_drop"]
                t["original_drops"] += a["dropped"]
                t["changed_drops"] += b["dropped"]
                t["additional_drops"] += max(0, b["dropped"] - a["dropped"])
                t["retained"] += a["strict"] and b["strict"]
                t["gained"] += b["strict"] and not a["strict"]
                t["regressed"] += a["strict"] and not b["strict"]
                t["historical_reads"] += len(new["baseline"])
        output[str(seed)] = result
    print(
        json.dumps(
            dict(
                scope="All novel cases, paired within seed. Only force limit changes "
                "18 to 19 N. Prior actions are replayed, and historical surface "
                "reads are actually resampled and charged. This is a synthetic "
                "intervention on a grouping-related parameter.",
                seeds=output,
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
