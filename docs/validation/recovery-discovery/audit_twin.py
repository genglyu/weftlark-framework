"""Replay one frozen policy in two offline worlds differing only in decay."""

import argparse
import copy
import hashlib
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
LAB = ROOT / "examples/recovery_lab"


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("directory", type=Path)
    args = p.parse_args()
    summary = json.loads((args.directory / "summary.json").read_text())
    for path, pin in (
        (LAB / "bench.py", summary["bench_sha256"]),
        (LAB / "policy_v3.py", summary["policy_sha256"]["v3"]),
        (HERE / "north/final.py", summary["policy_sha256"]["north_final"]),
    ):
        if sha(path) != pin:
            raise ValueError("frozen input changed")
    sys.path.insert(0, str(LAB))
    import bench

    policy = bench.checked_policy(HERE / "north/final.py")
    cases = {(c["seed"], c["id"]): c for c in map(json.loads, (args.directory / "cases.jsonl").open())}
    runs = [
        r
        for r in map(json.loads, (args.directory / "runs.jsonl").open())
        if r["policy"] == "north_final" and r["metrics"]["strict"]
    ]
    for r in runs:
        c = cases[r["seed"], r["id"]]
        if c["cohort"] != "regressed_71" or c["world"]["decay"] != 0:
            continue
        if any(s["action"]["op"] == "carry" for s in c["prior"]):
            continue
        pair = []
        for decay in (0, 0.02):
            w, ctx = copy.deepcopy(c["world"]), copy.deepcopy(c["context"])
            w["decay"] = decay
            run = bench.run_trial(w, ctx, lambda x: bench.call_policy(policy, x), "twin")
            prefix = []
            for step in run["steps"]:
                prefix.append(dict(action=step["action"], result=step["result"]))
                if step["action"]["op"] == "carry":
                    break
            pair.append(
                dict(
                    decay=decay,
                    prefix=prefix,
                    delivered=run["physical_success"],
                    success=run["success"],
                    final=run["final"],
                )
            )
        a, b = pair
        if (
            a["delivered"]
            and not b["delivered"]
            and a["prefix"][:-1] == b["prefix"][:-1]
            and a["prefix"][-1]["action"] == b["prefix"][-1]["action"]
            and b["prefix"][-1]["result"]["status"] == "dropped"
        ):
            recorded = [dict(action=s["action"], result=s["result"]) for s in r["result"]["steps"]]
            require_prefix = recorded[: len(a["prefix"])]
            if require_prefix != a["prefix"]:
                raise ValueError("original replay mismatch")
            print(
                json.dumps(
                    dict(
                        scope="Separate synthetic counterfactual, not a scored trial. "
                        "Decay is changed at recovery start after a first attempt with no carry.",
                        seed=r["seed"],
                        id=r["id"],
                        policy="north_final",
                        initial_public=c["context"],
                        branches=pair,
                    ),
                    indent=2,
                )
            )
            return
    raise ValueError("no qualifying twins")


if __name__ == "__main__":
    main()
