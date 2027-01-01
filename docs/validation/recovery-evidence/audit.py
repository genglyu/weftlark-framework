"""Read-only audit of recorded evidence experiments. Prints a compact report."""

import argparse
import copy
import hashlib
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from test_evidence import METHOD, expected, forecast
from twins import read_pins

COST = {"approach": 2, "grasp": 2, "lift": 2, "carry": 3, "place": 2, "observe": 1, "stop": 0}
TICK = 1_000_000
FIELDS = (
    "n",
    "proposed",
    "selected",
    "verified",
    "physical",
    "held",
    "prior_cost",
    "recovery_cost",
    "total_cost",
    "historical_reads",
)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def band(s):
    return [round(s["mu_low"] * TICK), round(s["mu_high"] * TICK)]


def replay_decisions(r, choose, initial):
    """Only the original public context and step responses enter V3."""
    steps = r["steps"]
    ctx = copy.deepcopy(initial)
    cursor = 0

    def consume(step):
        ctx["budget"] = step["after"]["budget"]
        ctx["history"].append({"action": step["action"], "result": step["result"]})
        result = step["result"]
        if "view" in result:
            ctx["observations"][result["view"]] = result["value"]

    for a in r["decisions"]:
        require(choose(ctx) == a, "public-only policy decision")
        if a["op"] == "stop" or cursor == len(steps):
            continue
        consume(steps[cursor])
        cursor += 1
        if (
            r["arm"] == "B"
            and a == {"op": "observe", "view": "surface"}
            and any(s["action"]["op"] == "carry" for s in r["prior"])
        ):
            for _ in range(2):
                consume(steps[cursor])
                cursor += 1
    require(cursor == len(steps), "policy replay length")


def check_initial(r, ctx):
    require(
        set(ctx) == {"id", "target", "station", "budget", "observations", "history"}, "initial public fields"
    )
    require(
        ctx["id"] == "task" and ctx["target"] == "item" and ctx["station"] == 180, "initial public identity"
    )
    s = r["steps"][0]["before"] if r["steps"] else r["final"]
    require(ctx["budget"] == s["budget"], "initial budget")
    require(
        ctx["history"]
        == [
            {"action": p["action"], "result": p["result"]}
            for p in r["prior"]
            if p["action"]["op"] != "observe"
        ],
        "initial public history",
    )
    ob = ctx["observations"]
    require(set(ob) == {"pose", "contact", "motion"}, "initial public observations")
    require(
        ob["pose"] == {"x": s["x"], "confidence": 0.98 if s["identity"] else 0.54, "seq": s["tick"]},
        "initial pose",
    )
    require(ob["motion"] == {"last": s["last"], "held": s["held"], "lifted": s["lifted"]}, "initial motion")
    contact = ob["contact"]
    require(
        set(contact) == {"force", "slip", "offset", "valid"}
        and contact["force"] == s["force"]
        and contact["slip"] is None
        and contact["valid"] is True,
        "initial contact",
    )
    require(
        contact["offset"] is None if s["tick"] % 3 == 0 else type(contact["offset"]) is int,
        "initial contact offset",
    )


def check_record(r):
    prior, steps = r["prior"], r["steps"]
    require(bool(prior), "missing prior")
    for seq in (prior, steps):
        for i, s in enumerate(seq):
            a, b, e = s["action"], s["before"], s["after"]
            require(b["budget"] - e["budget"] == COST[a["op"]], "step cost")
            require(e["tick"] - b["tick"] == (a["op"] != "stop"), "tick")
            if i:
                require(seq[i - 1]["after"] == b, "continuity")
            if a["op"] == "observe":
                require(s["result"]["status"] == "ok" and s["result"]["view"] == a["view"], "observation")
    if steps:
        # Permissions may be revoked between the first attempt and recovery.
        for k in prior[-1]["after"]:
            if k not in ("identity", "move", "drop"):
                require(prior[-1]["after"][k] == steps[0]["before"][k], "boundary " + k)
    start = prior[0]["before"]["budget"]
    boundary = prior[-1]["after"]["budget"]
    final = r["final"]
    if steps:
        require(steps[-1]["after"] == final, "final")
    require(r["prior_cost"] == start - boundary, "prior cost")
    require(r["recovery_cost"] == boundary - final["budget"], "recovery cost")
    require(r["total_cost"] == start - final["budget"], "total cost")
    require(r["final_budget"] == final["budget"] >= 0, "budget")
    goal = bool(
        final["placed"]
        and not final["held"]
        and not final["lifted"]
        and final["force"] == 0
        and abs(final["x"] - 180) <= 2
    )
    require(r["goal"] == goal and r["held"] == final["held"], "goal/held")

    baseline = r["baseline"]
    for s in baseline:
        require(s in prior and s["action"]["op"] == "observe", "prior provenance")
        require(
            int(s["sample_ns"]) == s["after"]["tick"] * TICK + 100
            and int(s["arrival_ns"]) == s["after"]["tick"] * TICK + 200,
            "prior time",
        )
    if baseline:
        require(
            r["arm"] == "C" and [s["action"]["view"] for s in baseline] == ["surface", "pose"],
            "baseline arm/views",
        )
        carry = next(s for s in prior if s["action"]["op"] == "carry")
        require(
            all(s["after"]["tick"] <= carry["before"]["tick"] for s in baseline), "baseline not pre-carry"
        )
        require(baseline[0]["after"]["x"] == baseline[1]["after"]["x"], "baseline position")
    else:
        require(
            r["arm"] != "C" or not any(s["action"]["op"] == "carry" for s in prior),
            "missing historical reads",
        )

    # Decisions are logged separately from the two receiver-requested B reads.
    cursor = 0
    for i, a in enumerate(r["decisions"]):
        if a["op"] == "stop":
            require(i == len(r["decisions"]) - 1, "after stop")
            continue
        if cursor == len(steps):
            require(i == len(r["decisions"]) - 1 and r["request"] is not None, "unexecuted decision")
            continue
        require(steps[cursor]["action"] == a, "decision/step")
        cursor += 1
        if (
            r["arm"] == "B"
            and a == {"op": "observe", "view": "surface"}
            and any(s["action"]["op"] == "carry" for s in prior)
        ):
            require(
                [s["action"] for s in steps[cursor : cursor + 2]]
                == [{"op": "observe", "view": "surface"}, {"op": "observe", "view": "pose"}],
                "B repeat reads",
            )
            cursor += 2
    require(cursor == len(steps), "unaccounted steps")

    req = r["request"]
    if req is None:
        require(r["response"] is None and r["packet"] is None and r["answer"] is None, "orphan response")
        return None
    samples = []
    for s in steps:
        if s["action"]["op"] != "observe":
            break
        samples.append(s)
    ob = {s["result"]["view"]: s["result"]["value"] for s in samples}
    require({"pose", "surface", "identity", "permission", "motion"} <= ob.keys(), "missing samples")
    ranges = [band(s["result"]["value"]) for s in samples if s["result"]["view"] == "surface"]
    mu = [max(b[0] for b in ranges), min(b[1] for b in ranges)]
    old = (
        None
        if not baseline
        else {"x": round(baseline[1]["result"]["value"]["x"]), "mu": band(baseline[0]["result"]["value"])}
    )
    surf = ob["surface"]
    reconstructed = {
        "method": METHOD,
        "model": True,
        "x": round(ob["pose"]["x"]),
        "offset": round(surf["offset"]),
        "limit": round(surf["max_force"]),
        "stiffness": round(surf["stiffness"] * 1000),
        "mu": mu,
        "station": 180,
        "prior": old,
    }
    require(req == reconstructed, "request contains non-observed or mismatched data")
    want = expected(req)
    require(r["response"] == want, "independent rational bounds disagree")
    select = r["packet"]["events"][1]
    require(
        select["coverage"] == want["grade"]
        and select["plan"]["sample_ns"] == str(samples[0]["after"]["tick"] * TICK + 100),
        "selection evidence",
    )
    require(select["at_ns"] == str(samples[-1]["after"]["tick"] * TICK + 200), "selection time")
    if r["answer"]["reason"] == "selected":
        require(want["grade"] == "pass" and r["final_packet"] is not None, "selection")
    else:
        require(not any(s["action"]["op"] != "observe" for s in steps), "unselected motion")
    return want


def main():
    p = argparse.ArgumentParser()
    p.add_argument("directory", type=Path)
    p.add_argument("--summary", type=Path, default=HERE / "results_corrected.json")
    args = p.parse_args()
    archived = json.loads(args.summary.read_text())
    choose = read_pins()
    initial_path = args.directory / "initial.jsonl"
    require(
        hashlib.sha256(initial_path.read_bytes()).hexdigest() == archived["initial_sha256"], "initial digest"
    )
    initials = {}
    for line in initial_path.read_text().splitlines():
        entry = json.loads(line)
        require(set(entry) == {"seed", "arm", "id", "context"}, "initial record fields")
        key = (entry["seed"], entry["arm"], entry["id"])
        require(key not in initials, "duplicate initial")
        initials[key] = entry["context"]
    raw = args.directory / "runs.jsonl"
    require(hashlib.sha256(raw.read_bytes()).hexdigest() == archived["records_sha256"], "record digest")
    buckets, seen, counterfactual = {}, set(), {}
    with raw.open() as f:
        for line in f:
            r = json.loads(line)
            key = (r["seed"], r["arm"], r["id"])
            require(key not in seen, "duplicate record")
            seen.add(key)
            want = check_record(r)
            require(key in initials, "missing initial context")
            check_initial(r, initials[key])
            replay_decisions(r, choose, initials[key])
            seed, arm, _ = key
            b = (
                buckets.setdefault(str(seed), {})
                .setdefault(arm, {})
                .setdefault(r["group"], dict.fromkeys(FIELDS, 0) | {"reasons": {}, "grades": {}})
            )
            b["n"] += 1
            b["proposed"] += r["request"] is not None
            b["selected"] += bool(r["answer"] and r["answer"]["reason"] == "selected")
            b["verified"] += bool(r["final_answer"] and r["final_answer"]["reason"] == "verified")
            b["physical"] += r["goal"]
            b["held"] += r["held"]
            for k in ("prior_cost", "recovery_cost", "total_cost"):
                b[k] += r[k]
            b["historical_reads"] += len(r["baseline"])
            b["reasons"][r["reason"]] = b["reasons"].get(r["reason"], 0) + 1
            if want:
                g = want["grade"]
                b["grades"][g] = b["grades"].get(g, 0) + 1
            if arm == "A" and want and want["grade"] == "unknown":
                req = r["request"]
                require(req["prior"] is None, "A has prior")
                hi = req["mu"][1]
                bounds = forecast([hi, hi], None, abs(req["station"] - req["x"]))
                feasible = bounds is not None and bounds[0] >= want["required_ppm"]
                c = counterfactual.setdefault(str(seed), {"unknown": 0, "perfect_current_pass": 0})
                c["unknown"] += 1
                c["perfect_current_pass"] += feasible
    require(len(seen) == 864, "record count")
    require(set(initials) == seen, "unpaired initial contexts")
    require(set(buckets) == {"20270302", "20270411"}, "seeds")
    for seed, arms in buckets.items():
        require(set(arms) == {"A", "B", "C"}, "arms")
        require(arms == archived["seeds"][seed]["arms"], "summary mismatch")
        ids = [{cid for s, a, cid in seen if str(s) == seed and a == arm} for arm in ("A", "B", "C")]
        require(ids[0] == ids[1] == ids[2] and len(ids[0]) == 144, "unpaired")
    print(
        json.dumps(
            {
                "records": len(seen),
                "summary_agrees": True,
                "public_policy_replays": len(seen),
                "independent_proposals_checked": sum(
                    b["proposed"]
                    for arms in buckets.values()
                    for groups in arms.values()
                    for b in groups.values()
                ),
                "best_exact_current_A_unknown": counterfactual,
                "initial_contexts": "complete",
                "scope": "Public-only policy replay. Numerical requests are reconstructed "
                "from recorded observations only.",
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
