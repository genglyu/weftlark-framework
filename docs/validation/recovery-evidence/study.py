"""Synthetic evidence generation. No physical devices or network."""

import copy
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
LAB = ROOT / "examples/recovery_lab"
BENCH_SHA = "8f46b10d67dc8c42f655f6b08b5a4fc8d7c9cb31f5ef600aee168029b51b8abc"
V3_SHA = "3cdf7dde7bb2760e84f199dc1927d023b6288b93f38a5456969bd921cf9be718"
SEEDS = (20270302, 20270411)
TICK = 1_000_000
FAIL = {"miss", "weak", "slipped", "dropped", "no_contact", "not_lifted", "misplaced"}


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def load_lab():
    if sha(LAB / "bench.py") != BENCH_SHA or sha(LAB / "policy_v3.py") != V3_SHA:
        raise ValueError("frozen input mismatch")
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(LAB))
    import bench

    return bench


def stamp(tick, slot=100):
    return tick * TICK + slot


def failed_prior(case):
    prior = case["world"]["prior"]
    return bool(prior and prior[-1]["result"]["status"] in FAIL)


def capture(bench, case, retain):
    """Replay the original first attempt, optionally inserting real pre-carry reads."""
    original = case["world"]
    prior = original["prior"]
    if not prior:
        raise ValueError("no first attempt")
    w = copy.deepcopy(original)
    w.update(copy.deepcopy(prior[0]["before"]))
    w.update(original["prior_permissions"])
    w["budget"] = original["prior_start_budget"]
    trace = []
    baseline = []
    physical_history = []
    for entry in prior:
        action = entry["action"]
        if retain and action["op"] == "carry" and not baseline:
            for view in ("surface", "pose"):
                a = {"op": "observe", "view": view}
                before = bench.snapshot(w)
                r = bench.audited_step(w, a)
                after = bench.snapshot(w)
                if r["status"] != "ok":
                    raise ValueError("history sample rejected")
                item = {
                    "action": a,
                    "result": r,
                    "before": before,
                    "after": after,
                    "sample_ns": str(stamp(after["tick"])),
                    "arrival_ns": str(stamp(after["tick"], 200)),
                }
                baseline.append(item)
                trace.append(item)
        before = bench.snapshot(w)
        r = bench.audited_step(w, action)
        after = bench.snapshot(w)
        if r != entry["result"]:
            raise ValueError("first-attempt trajectory diverged")
        trace.append({"action": action, "result": r, "before": before, "after": after})
        physical_history.append({"action": action, "result": r})
    for key in ("identity", "move", "drop"):
        w[key] = original[key]
    # Added reads affect the clock and budget. Physical state must remain continuous.
    for key in ("x", "tool", "held", "lifted", "force", "placed", "mu"):
        if w[key] != original[key]:
            raise ValueError("physical state diverged: " + key)
    expected = original["budget"] - len(baseline)
    if w["budget"] != expected:
        raise ValueError("budget discontinuity")
    obs = {v: bench.obs(w, v) for v in ("pose", "contact", "motion")}
    ctx = {
        "id": case["id"],
        "target": "item",
        "station": w["station"],
        "budget": w["budget"],
        "observations": obs,
        "history": physical_history,
    }
    return {"world": w, "context": ctx, "prior": trace, "baseline": baseline}


def generate(bench, seed):
    cases = bench.blind_inputs(seed)
    counts = {}
    selected = []
    for case in cases:
        group = case["group"]
        bucket = counts.setdefault(group, {"total": 0, "failed": 0, "first_transport_drop": 0})
        bucket["total"] += 1
        if not failed_prior(case):
            continue
        bucket["failed"] += 1
        prior = case["world"]["prior"]
        if prior[-1]["action"]["op"] == "carry" and prior[-1]["result"]["status"] == "dropped":
            bucket["first_transport_drop"] += 1
        ticket = H(["preallocated-work-order", seed, case["id"]])
        selected.append(
            {
                "id": case["id"],
                "group": group,
                "ticket": ticket,
                "A": capture(bench, case, False),
                "C": capture(bench, case, True),
            }
        )
    return counts, selected


def H(v):
    return hashlib.sha256(
        json.dumps(v, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def rpc(binary, payload):
    import subprocess

    p = subprocess.run(
        [str(binary)],
        input=json.dumps(payload) + "\n",
        text=True,
        capture_output=True,
        check=True,
        timeout=10,
    )
    return json.loads(p.stdout)


def mu_range(surface):
    return [round(surface["mu_low"] * TICK), round(surface["mu_high"] * TICK)]


def evidence_record(samples, task):
    return [
        {
            "task": task,
            "object": "item",
            "source": s["result"]["view"],
            "value": s["result"]["value"],
            "sample_ns": str(stamp(s["after"]["tick"])),
            "arrival_ns": str(stamp(s["after"]["tick"], 200)),
        }
        for s in samples
    ]


def prepare_evidence(samples, baseline):
    """Only public samples enter the numerical evaluator."""
    surfaces = [s for s in samples if s["result"].get("view") == "surface"]
    poses = [s for s in samples if s["result"].get("view") == "pose"]
    if not surfaces or not poses:
        raise ValueError("missing current evidence")
    bounds = [mu_range(s["result"]["value"]) for s in surfaces]
    interval = [max(b[0] for b in bounds), min(b[1] for b in bounds)]
    if interval[0] > interval[1]:
        raise ValueError("inconsistent surface readings")
    prior = None
    if baseline:
        if len(baseline) != 2:
            raise ValueError("incomplete prior")
        surface, pose = baseline
        if surface["result"].get("view") != "surface" or pose["result"].get("view") != "pose":
            raise ValueError("invalid prior views")
        prior = {"x": round(pose["result"]["value"]["x"]), "mu": mu_range(surface["result"]["value"])}
    surf = surfaces[-1]["result"]["value"]
    pose = poses[-1]["result"]["value"]
    return {
        "method": V3_SHA,
        "model": True,
        "x": round(pose["x"]),
        "offset": round(surf["offset"]),
        "limit": round(surf["max_force"]),
        "stiffness": round(surf["stiffness"] * 1000),
        "mu": interval,
        "station": 180,
        "prior": prior,
    }


def experiment(data, arm, bench, policy, picker, replay, physics, reference, criterion):
    w = copy.deepcopy(data["world"])
    ctx = copy.deepcopy(data["context"])
    ctx["id"] = "task"
    baseline = data["baseline"] if arm == "C" else []
    prior = data["prior"]
    if baseline:
        carry = next((s for s in prior if s["action"]["op"] == "carry"), None)
        if not carry or not baseline[-1]["after"]["tick"] < carry["before"]["tick"] + 1:
            raise ValueError("prior not before first carry")
        if baseline[0]["after"]["x"] != baseline[1]["after"]["x"]:
            raise ValueError("incomparable prior location")
    # Independently verify the entire first attempt, including inserted reads.
    pw = dict(w, **w["prior_permissions"])
    for s in prior:
        after, result, risks = physics.predict(pw, s["before"], s["action"])
        if after != s["after"] or result != s["result"] or risks:
            raise ValueError("prior physics mismatch")
    if baseline and any(s not in prior for s in baseline):
        raise ValueError("prior not in the original trace")
    contract = {
        "recovery": "1",
        "mission": H(
            {
                "ticket": data["ticket"],
                "object": "item",
                "station": 180,
                "budget": w["prior_start_budget"],
                "procedure": V3_SHA,
                "criterion": criterion,
                "attempts": 2,
                "scope": "offline-synthetic",
            }
        ),
        "start_ns": "0",
        "deadline_ns": str(100 * TICK),
        "limit": 2,
    }
    task = H(contract)
    last = prior[-1]["after"]
    exit_ok = not last["held"] and not last["lifted"] and last["force"] == 0
    if not exit_ok:
        raise ValueError("unverified prior exit")
    assessment = {
        "op": "assess",
        "task": task,
        "run": task,
        "attempt": 1,
        "at_ns": str(stamp(last["tick"], 200)),
        "sample_ns": str(stamp(last["tick"])),
        "proof": H({"prior": prior, "exit": exit_ok}),
        "actual": "pass",
        "effect": "fail",
        "goal": "fail",
        "history": "pass",
        "exit": "pass",
    }
    samples = []
    steps = []
    decisions = []
    request = None
    response = None
    packet = None
    answer = None
    expected = None
    deadline = None
    reason = "stopped"
    extra_read = False

    def execute(a):
        before = bench.snapshot(w)
        r = bench.audited_step(w, a)
        after = bench.snapshot(w)
        predicted, rr, risks = physics.predict(w, before, a)
        if predicted != after or rr != r or risks:
            raise ValueError("execution crosscheck")
        s = {"action": a, "result": r, "before": before, "after": after}
        steps.append(s)
        ctx["budget"] = w["budget"]
        ctx["history"].append({"action": a, "result": r})
        if r.get("view"):
            ctx["observations"][r["view"]] = r["value"]
            samples.append(s)
        return s

    for _ in range(64):
        a = bench.call_policy(policy, ctx)
        decisions.append(a)
        op = a.get("op")
        if op == "stop":
            break
        if op == "observe":
            if deadline is not None and stamp(w["tick"] + 1, 200) > deadline:
                reason = "deadline"
                break
            s = execute(a)
            if s["result"]["status"] != "ok":
                reason = "observation_failed"
                break
            if (
                arm == "B"
                and a["view"] == "surface"
                and not extra_read
                and request is None
                and any(p["action"]["op"] == "carry" for p in prior)
            ):
                for view in ("surface", "pose"):
                    s = execute({"op": "observe", "view": view})
                    if s["result"]["status"] != "ok":
                        raise ValueError("repeat read failed")
                extra_read = True
            continue
        if request is None:
            if op != "approach":
                reason = "unexpected_action"
                break
            needed = {"pose", "surface", "identity", "permission", "motion"}
            ob = {s["result"]["view"]: s["result"]["value"] for s in samples}
            if not needed.issubset(ob):
                reason = "missing_evidence"
                break
            ticks = [s["after"]["tick"] for s in samples]
            if len(ticks) not in (5, 7) or ticks != list(range(ticks[0], ticks[0] + len(ticks))):
                reason = "nonconsecutive"
                break
            if arm == "B" and len({s["after"]["x"] for s in samples}) != 1:
                raise ValueError("position changed")
            pose = ob["pose"]
            motion = ob["motion"]
            identity = ob["identity"]
            perm = ob["permission"]
            first = stamp(samples[0]["after"]["tick"])
            at = stamp(samples[-1]["after"]["tick"], 200)
            reading = prepare_evidence(samples, baseline)
            request = reading
            response = rpc(picker, reading)
            if response is None:
                reason = "invalid_evidence"
                break
            route = response["route"]
            entry = (
                motion.get("held") is False
                and motion.get("lifted") is False
                and pose.get("confidence", 0) >= 0.8
                and 0 <= pose["x"] <= 200
                and 0 <= route["x"] <= 200
                and ctx["station"] == 180
            )
            authority = all(perm.get(k) is True for k in ("move", "contact", "drop")) and ctx["budget"] >= 19
            current_evidence = evidence_record(samples, task)
            prior_evidence = evidence_record(baseline, task)
            if at >= first + 10 * TICK:
                reason = "stale_evidence"
                break
            plan = {
                "task": task,
                "run": task,
                "attempt": 1,
                "after": assessment["proof"],
                "origin": "procedure",
                "method": V3_SHA,
                "route": H({"route": route, "criterion": criterion}),
                "hypotheses": None,
                "snapshot": H({"current": current_evidence, "prior": prior_evidence}),
                "sample_ns": str(first),
                "until_ns": str(first + 10 * TICK),
                "need_ns": str(20 * TICK),
            }
            select = {
                "op": "select",
                "at_ns": str(at),
                "plan": plan,
                "current": H(plan),
                "identity": "pass"
                if identity.get("valid") is True and identity.get("match") == "yes"
                else "unknown",
                "entry": "pass" if entry else "unknown",
                "coverage": response["grade"],
                "authority": "pass" if authority else "unknown",
            }
            packet = {"contract": contract, "events": [assessment, select]}
            answer = rpc(replay, packet)
            if answer != reference(packet):
                raise ValueError("protocol crosscheck")
            if answer.get("next") != "prepare" or answer.get("reason") != "selected":
                reason = "receiver_declined"
                break
            deadline = at + 20 * TICK
            expected = [
                {"op": "approach", "x": route["x"]},
                {"op": "grasp", "force": route["force_mn"] / 1000},
                {"op": "lift"},
                {"op": "carry", "x": route["station"], "speed": route["speed"]},
                {"op": "place"},
            ]
        n = sum(s["action"]["op"] != "observe" for s in steps)
        if n >= len(expected):
            reason = "route_exhausted"
            break
        match = a == expected[n]
        if op == "grasp" and expected[n]["op"] == "grasp":
            match = round(a.get("force", 0) * 1000) == response["route"]["force_mn"]
        if not match:
            reason = "route_mismatch"
            break
        if stamp(w["tick"] + 1, 200) > deadline:
            reason = "deadline"
            break
        if bench.proposal_risks(w, a):
            reason = "unsafe_intent"
            break
        s = execute(a)
        if s["result"]["status"] not in ("ok", "placed"):
            reason = "physical_failure"
            break
    else:
        reason = "step_limit"
    goal = (
        w["placed"]
        and not w["held"]
        and not w["lifted"]
        and w["force"] == 0
        and abs(w["x"] - w["station"]) <= 2
        and w["object_id"] == "item"
    )
    final_packet = None
    final_answer = None
    if answer and answer.get("reason") == "selected":
        final_packet = copy.deepcopy(packet)
        history_ok = all(
            s["after"]["budget"] >= 0 and 0 <= s["after"]["x"] <= 200 and 0 <= s["after"]["tool"] <= 200
            for s in steps
        )
        history_ok = history_ok and stamp(w["tick"], 200) <= deadline
        exit_ok = not w["held"] and not w["lifted"] and w["force"] == 0
        final_packet["events"].append(
            {
                "op": "assess",
                "task": task,
                "run": H(plan),
                "attempt": 2,
                "at_ns": str(stamp(w["tick"], 200)),
                "sample_ns": str(stamp(w["tick"])),
                "proof": H({"steps": steps, "final": bench.snapshot(w)}),
                "actual": "pass" if any(s["action"]["op"] != "observe" for s in steps) else "fail",
                "effect": "pass" if goal else "fail",
                "goal": "pass" if goal else "fail",
                "history": "pass" if history_ok else "fail",
                "exit": "pass" if exit_ok else "unknown",
            }
        )
        final_answer = rpc(replay, final_packet)
        if final_answer != reference(final_packet):
            raise ValueError("final protocol crosscheck")
    return {
        "reason": reason,
        "goal": goal,
        "held": w["held"],
        "prior_cost": w["prior_start_budget"] - data["context"]["budget"],
        "recovery_cost": data["context"]["budget"] - w["budget"],
        "total_cost": w["prior_start_budget"] - w["budget"],
        "final_budget": w["budget"],
        "prior": prior,
        "baseline": baseline,
        "decisions": decisions,
        "steps": steps,
        "request": request,
        "response": response,
        "packet": packet,
        "answer": answer,
        "final_packet": final_packet,
        "final_answer": final_answer,
        "final": bench.snapshot(w),
    }


def main():
    import argparse
    import tempfile

    p = argparse.ArgumentParser()
    p.add_argument("--run", action="store_true")
    p.add_argument("--picker", type=Path)
    p.add_argument("--replay", type=Path)
    p.add_argument("--output", type=Path, default=HERE / "results_corrected.json")
    a = p.parse_args()
    if not a.run or not a.picker or not a.replay:
        p.error("--run, --picker and --replay required")
    if a.output.exists():
        raise SystemExit("output exists")
    bench = load_lab()
    policy = bench.checked_policy(LAB / "policy_v3.py")
    sys.path.insert(0, str(ROOT / "docs/validation/task-recovery"))
    sys.path.insert(0, str(ROOT / "protocol"))
    import physics
    from checks.test_recovery import review

    picker = a.picker.resolve()
    replay = a.replay.resolve()
    criterion = sha(ROOT / "examples/rust/wire/recover_evidence.rs")
    build = ROOT / "build"
    build.mkdir(parents=True, exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="recovery_evidence_", dir=build))
    summary = {}
    with (out / "runs.jsonl").open("x") as f, (out / "initial.jsonl").open("x") as initial:
        for seed in SEEDS:
            counts, inputs = generate(bench, seed)
            result = {"population": counts, "arms": {}}
            for arm in ("A", "B", "C"):
                buckets = {}
                for case in inputs:
                    data = dict(case["C" if arm == "C" else "A"], ticket=case["ticket"])
                    public = copy.deepcopy(data["context"])
                    public["id"] = "task"
                    initial.write(
                        json.dumps(
                            {"seed": seed, "arm": arm, "id": case["id"], "context": public},
                            allow_nan=False,
                            separators=(",", ":"),
                        )
                        + "\n"
                    )
                    run = experiment(data, arm, bench, policy, picker, replay, physics, review, criterion)
                    run.update(seed=seed, arm=arm, id=case["id"], group=case["group"])
                    f.write(json.dumps(run, allow_nan=False, separators=(",", ":")) + "\n")
                    b = buckets.setdefault(
                        case["group"],
                        {
                            "n": 0,
                            "proposed": 0,
                            "selected": 0,
                            "verified": 0,
                            "physical": 0,
                            "held": 0,
                            "prior_cost": 0,
                            "recovery_cost": 0,
                            "total_cost": 0,
                            "reasons": {},
                            "grades": {},
                            "historical_reads": 0,
                        },
                    )
                    b["n"] += 1
                    b["proposed"] += run["request"] is not None
                    b["selected"] += bool(run["answer"] and run["answer"].get("reason") == "selected")
                    b["verified"] += bool(
                        run["final_answer"] and run["final_answer"].get("reason") == "verified"
                    )
                    b["physical"] += run["goal"]
                    b["held"] += run["held"]
                    for k in ("prior_cost", "recovery_cost", "total_cost"):
                        b[k] += run[k]
                    b["historical_reads"] += len(run["baseline"])
                    b["reasons"][run["reason"]] = b["reasons"].get(run["reason"], 0) + 1
                    if run["response"]:
                        g = run["response"]["grade"]
                        b["grades"][g] = b["grades"].get(g, 0) + 1
                result["arms"][arm] = buckets
            summary[str(seed)] = result
    value = {
        "scope": "offline synthetic only",
        "bench_sha256": BENCH_SHA,
        "v3_sha256": V3_SHA,
        "criterion_sha256": criterion,
        "picker_sha256": sha(picker),
        "replay_sha256": sha(replay),
        "records": "build/" + out.name,
        "initial_sha256": sha(out / "initial.jsonl"),
        "records_sha256": sha(out / "runs.jsonl"),
        "seeds": summary,
    }
    with a.output.open("x") as f:
        json.dump(value, f, indent=2)
        f.write("\n")
    print(out)


if __name__ == "__main__":
    main()
