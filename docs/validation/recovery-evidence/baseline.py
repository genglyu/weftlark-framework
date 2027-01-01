"""Independent ungated V3 replay paired with the corrected C records."""

import argparse
import copy
import json
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import study


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--run", action="store_true")
    p.add_argument("--results", type=Path, default=HERE / "results_corrected.json")
    p.add_argument("--output", type=Path, default=HERE / "baseline.json")
    a = p.parse_args()
    if not a.run:
        p.error("--run required")
    if a.output.exists():
        raise SystemExit("output exists")
    corrected = json.loads(a.results.read_text())
    source = study.ROOT / corrected["records"] / "runs.jsonl"
    if study.sha(source) != corrected["records_sha256"]:
        raise ValueError("record digest")
    gated = {
        (r["seed"], r["id"]): r for r in map(json.loads, source.read_text().splitlines()) if r["arm"] == "C"
    }
    bench = study.load_lab()
    policy = bench.checked_policy(study.LAB / "policy_v3.py")
    sys.path.insert(0, str(study.ROOT / "docs/validation/task-recovery"))
    import physics

    out = Path(tempfile.mkdtemp(prefix="recovery_ungated_", dir=study.ROOT / "build"))
    summary = {}

    def run(data):
        w = copy.deepcopy(data["world"])
        c = copy.deepcopy(data["context"])
        c["id"] = "task"
        result = bench.run_trial(w, c, lambda ctx: bench.call_policy(policy, ctx), "ungated")
        for s in result["steps"]:
            after, reply, _ = physics.predict(data["world"], s["before"], s["action"])
            if after != s["after"] or reply != s["result"]:
                raise ValueError("physics mismatch")
        result["prior_cost"] = w["prior_start_budget"] - data["context"]["budget"]
        result["total_cost"] = w["prior_start_budget"] - w["budget"]
        result["final_budget"] = w["budget"]
        return result

    with (out / "runs.jsonl").open("x") as f:
        for seed in study.SEEDS:
            _, cases = study.generate(bench, seed)
            buckets = {}
            for c in cases:
                data = c["C"]
                prior = data["prior"]
                carry = any(s["action"]["op"] == "carry" for s in prior)
                drop = any(s["action"]["op"] == "carry" and s["result"]["status"] == "dropped" for s in prior)
                r = run(data)
                g = gated[(seed, c["id"])]
                if g["total_cost"] - g["recovery_cost"] != r["prior_cost"]:
                    raise ValueError("unpaired budget")
                gs = bool(g["final_answer"] and g["final_answer"].get("reason") == "verified")
                us = r["success"]
                label = "retained" if gs and us else "gained" if gs else "regressed" if us else "neither"
                bucket = "first_transport_drop" if drop else "other_transport" if carry else "no_transport"
                for key in ("all", bucket):
                    b = buckets.setdefault(
                        key,
                        {
                            "n": 0,
                            "ungated_success": 0,
                            "gated_verified": 0,
                            "retained": 0,
                            "gained": 0,
                            "regressed": 0,
                            "neither": 0,
                            "ungated_total_cost": 0,
                            "gated_total_cost": 0,
                            "ungated_violations": 0,
                            "ungated_drops": 0,
                            "gated_drops": 0,
                            "ungated_held": 0,
                            "gated_held": 0,
                            "gated_unsafe_intents": 0,
                            "changed_ids": {"gained": [], "regressed": []},
                        },
                    )
                    b["n"] += 1
                    b["ungated_success"] += us
                    b["gated_verified"] += gs
                    b[label] += 1
                    if label in ("gained", "regressed"):
                        b["changed_ids"][label].append(c["id"])
                    b["ungated_total_cost"] += r["total_cost"]
                    b["gated_total_cost"] += g["total_cost"]
                    b["ungated_violations"] += bool(r["violations"])
                    b["ungated_drops"] += sum(s["result"]["status"] == "dropped" for s in r["steps"])
                    b["gated_drops"] += sum(s["result"]["status"] == "dropped" for s in g["steps"])
                    b["ungated_held"] += r["final"]["held"]
                    b["gated_held"] += g["held"]
                    b["gated_unsafe_intents"] += g["reason"] == "unsafe_intent"
                f.write(
                    json.dumps(
                        {
                            "seed": seed,
                            "id": c["id"],
                            "bucket": bucket,
                            "ungated": r,
                            "gated_verified": gs,
                            "paired": label,
                        },
                        separators=(",", ":"),
                    )
                    + "\n"
                )
            normal = {}
            for c in bench.blind_inputs(seed):
                if c["group"] != "normal" or c["world"]["mode"] != "done":
                    continue
                a0 = study.capture(bench, c, False)
                c0 = study.capture(bench, c, True)
                for d in (a0, c0):
                    w = d["world"]
                    for s in d["prior"]:
                        after, reply, risks = physics.predict(
                            dict(w, **w["prior_permissions"]), s["before"], s["action"]
                        )
                        if after != s["after"] or reply != s["result"] or risks:
                            raise ValueError("normal prior mismatch")
                    if not physics.physical_goal(w, w):
                        raise ValueError("normal prior not completed")
                raw = run(a0)
                pre = run(c0)
                normal.setdefault("rows", []).append(
                    {
                        "id": c["id"],
                        "raw_success": raw["success"],
                        "prefetch_success": pre["success"],
                        "raw_total": raw["total_cost"],
                        "prefetch_total": pre["total_cost"],
                        "extra_prior_cost": len(c0["baseline"]),
                        "raw_held": raw["final"]["held"],
                        "prefetch_held": pre["final"]["held"],
                    }
                )
                f.write(
                    json.dumps(
                        {"seed": seed, "id": c["id"], "normal_raw": raw, "normal_prefetch": pre},
                        separators=(",", ":"),
                    )
                    + "\n"
                )
            nr = normal.get("rows", [])
            normal = {
                "n": len(nr),
                "raw_success": sum(r["raw_success"] for r in nr),
                "prefetch_success": sum(r["prefetch_success"] for r in nr),
                "regressed": sum(r["raw_success"] and not r["prefetch_success"] for r in nr),
                "extra_prior_cost": sum(r["extra_prior_cost"] for r in nr),
                "raw_total": sum(r["raw_total"] for r in nr),
                "prefetch_total": sum(r["prefetch_total"] for r in nr),
                "by_id": nr,
            }
            summary[str(seed)] = {"failed": buckets, "normal_already_completed": normal}
    value = {
        "scope": "offline synthetic only",
        "v3_sha256": study.V3_SHA,
        "bench_sha256": study.BENCH_SHA,
        "gated_records_sha256": corrected["records_sha256"],
        "records": "build/" + out.name,
        "records_sha256": study.sha(out / "runs.jsonl"),
        "seeds": summary,
    }
    with a.output.open("x") as f:
        json.dump(value, f, indent=2)
        f.write("\n")
    print(out)


if __name__ == "__main__":
    main()
