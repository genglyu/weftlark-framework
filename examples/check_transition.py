"""Audit a frozen slider study without MuJoCo. Optional exact Rust event replay."""

import argparse
import itertools
import math
from collections import Counter
from pathlib import Path

from weftlark.lock import canonical, digest, parse, require, verify
from weftlark.sim.archive import load, table
from weftlark.sim.transport import Lines
from weftlark.transition import check

from . import transition_model as m

COMPLETED = {"early", "consult", "boundary", "ask_regulate"}
OPEN = {"no_exit_proof", "brake_loss", "brake_loss_end"}
REASONS = {
    **dict.fromkeys(COMPLETED, "finish"),
    **dict.fromkeys(["midway", "ramp_end", *OPEN], "interrupted"),
    **dict.fromkeys(["late", "silence", "support_unknown"], "transfer_late"),
    "missing": "missing",
    "preempt": "authority",
    "no_capture_proof": "transfer_abort",
    "ask_coast": "outside_entry",
}


def physics(data):
    """Integrate each applied force analytically, independently of each engine step."""
    r, truth, forces = data["summary"], data["truth"], data["forces"]
    n = 10 // r["step_ms"]
    semi = r["step_ms"] / 1000 if r["engine"] == "physx" else 0
    barrier = r["barrier_ms"] // 10
    require(
        r["end_ms"] == 10 * len(forces) and len(truth) == len(forces) * n + 1, "truncated plant"
    )
    x0, v0 = truth[0]
    misses = []
    worst = [0, 0]
    for k, (tick, owner, u) in enumerate(forces):
        require(k == tick and type(u) is int and abs(u) <= 20000, "bad force")
        if k >= barrier:
            require(owner in ("coast", "platform"), "ordinary force after barrier")
        if owner == "coast":
            require(u == 0, "powered coast")
        for j in range(1, n + 1):
            t = j * 0.01 / n
            x, v = truth[k * n + j]
            dx = abs(x - (x0 + v0 * t + 0.5 * u * t * (t + semi)))
            dv = abs(v - (v0 + u * t))
            require(math.isfinite(dx) and math.isfinite(dv), "invalid state")
            worst = [max(worst[0], dx), max(worst[1], dv)]
            if dx > (m.DX if semi else 1e-8) or dv > (m.DV if semi else 1e-8):
                misses.append(
                    dict(
                        run=r["run"],
                        tick=k,
                        substep=j,
                        owner=owner,
                        barrier=barrier,
                        dx_mm=dx,
                        dv_mm_s=dv,
                    )
                )
        x0, v0 = truth[(k + 1) * n]
    goal = 18 if r["reason"] == "finish" else 0
    settled = all(abs(x - goal) <= 1 and abs(v) <= 10 for x, v in truth[-5 * n - 1 :])
    inside = all(abs(x) <= 40 and abs(v) <= 400 for x, v in truth)
    require(settled == r["settled"] and inside == r["history"], "wrong verdict")
    dist = max(abs(x - truth[barrier * n][0]) for x, _ in truth[barrier * n :])
    require(
        round(dist, 6) == r["post_mm"]
        and max(round(abs(s[0]), 6) for s in truth) == r["peak_mm"],
        "wrong excursion",
    )
    return settled, inside, dict(run=r["run"], worst=worst, misses=misses)


def commands(data):
    r, events, forces = data["summary"], data["events"], data["forces"]
    barriers, commands, acks, proofs = [], [], [], []
    accepted, decisions = [], []
    for raw, response in events:
        if response["barrier"]:
            t, phase = response["barrier"]
            if phase == "retiring":
                barriers.append(int(t) // 1_000_000)
        e = raw.get("packet", {}).get("event", {})
        if e.get("op") == "ack":
            acks.append(e["seq"])
        if e.get("op") in {"effect", "exit", "violation", "verify"}:
            proofs.append(e["op"])
            require(int(e["at_ns"]) == r["end_ms"] * 1_000_000, "early verdict")
        if "check" in raw:
            accepted.append(raw["check"])
            decisions.append(response["decision"])
        w = response["result"]["write"]
        if w:
            require(not barriers, "write after retirement")
            commands.append([int(w["ends_ns"]) // 10_000_000 - 1, w["values"][0]])
            require(w["seq"] == len(commands), "unordered dispatch")
    require(barriers == [r["barrier_ms"]], "bad retirement")
    require(
        commands
        == [[k, u] for k, owner, u in forces if owner in ("steady", "track", "transfer")],
        "unexplained actuation",
    )
    require(
        acks == list(range(1, r["ordinary"] + 1)) and len(acks) == len(commands),
        "receipt mismatch",
    )
    final = events[-1][1]["result"]
    require(
        (final["phase"], final["outcome"]) == (r["phase"], r["outcome"]), "wrong final state"
    )
    if r["case"] == "no_exit_proof":
        require(not proofs, "unexpected proof")
    else:
        expected = ["effect"] + ([] if r["history"] else ["violation"])
        if r["reason"] == "finish":
            expected.append("verify")
        if r["settled"]:
            expected.append("exit")
        require(proofs == expected, "wrong proof sequence")
    trace = data["trace"]
    if trace is None:
        require(r["case"].startswith("ask_") and not decisions, "missing consultation")
        return
    require(
        check(canonical(trace)) == dict(error=None, decisions=data["decisions"]),
        "transition history mismatch",
    )
    # At preemption the veto ends the guard before a commit is attempted.
    all_checks = trace["checks"] + [entry["check"] for entry in trace.get("transfer", [])]
    skip = int(data["decisions"][-1]["state"] == "inactive")
    require(
        accepted == all_checks[: len(all_checks) - skip]
        and decisions == data["decisions"][: len(data["decisions"]) - skip],
        "writer disagreement",
    )
    for tick, item in enumerate(all_checks):
        frame = item["frame"]
        if frame is not None:
            key = frame["evidence"]
            facts = data["evidence"][key]
            state = data["truth"][tick * (10 // r["step_ms"])]
            require(
                facts["pin"] == trace["intent"]["pin"]
                and digest(canonical(facts)) == key
                and facts["encoder"] == [round(x * 1000) for x in state],
                "wrong evidence",
            )
    if "transfer" in trace:
        first = r["transition_ms"] // 10
        for tick, step in enumerate(trace["transfer"], start=first):
            write = step["write"]
            require(
                int(write["starts_ns"]) == tick * 10_000_000
                and int(write["ends_ns"]) == (tick + 1) * 10_000_000
                and commands[write["seq"] - 1][0] == tick,
                "previous write mismatch",
            )


def outcomes(data):
    r = data["summary"]
    case = r["case"]
    require(r["reason"] == REASONS[case], "unexpected termination")
    settled, inside, coverage = physics(data)
    require(settled == (not case.startswith("brake_loss")), "recovery mismatch")
    recovery = "pass"
    if case in COMPLETED:
        recovery = "not_needed"
    elif case == "no_exit_proof":
        recovery = "unknown"
    elif not settled:
        recovery = "fail"
    require(recovery == r["recovery"], "wrong recovery assessment")
    expected = "success" if case in COMPLETED else "unknown" if inside else "failure"
    require(
        r["phase"] == ("retiring" if case in OPEN else "closed") and r["outcome"] == expected,
        "incorrect outcome or exit",
    )
    require((r["capture_ms"] is not None) == (case in COMPLETED), "false takeover")
    if case in COMPLETED:
        require(
            r["transition_ms"] < r["capture_ms"] <= r["transition_ms"] + 360
            and r["physical_capture_ms"] <= r["capture_ms"],
            "unwitnessed switch",
        )
    if case == "no_capture_proof":
        require(
            r["physical_capture_ms"] and r["barrier_ms"] == r["transition_ms"] + 360,
            "unexpected abort",
        )
    if case in {"preempt", "late", "silence", "support_unknown", "ask_coast", "missing"}:
        require(r["transition_ms"] is None, "unexpected transition")
    if case == "support_unknown":
        require("release" in [d["reason"] for d in data["decisions"]], "missing release check")
    if case == "boundary":
        require(r["transition_ms"] == 460, "lost exact fit")
    if case in ("late", "silence", "support_unknown"):
        require(r["barrier_ms"] == 470, "wrong time reserve")
    commands(data)
    return coverage


def pairs(group):
    require(group["consult"]["truth"] == group["ask_regulate"]["truth"], "unequal feedback")
    require(
        group["consult"]["summary"]["maintained"] == 41
        and group["ask_regulate"]["summary"]["maintained"] == 0,
        "ownership mismatch",
    )
    require(group["midway"]["truth"] == group["no_exit_proof"]["truth"], "different recovery")
    for first, other in (("midway", "brake_loss"), ("ramp_end", "brake_loss_end")):
        s = group[first]["summary"]
        cut = s["barrier_ms"] // s["step_ms"] + 1
        require(
            group[first]["truth"][:cut] == group[other]["truth"][:cut],
            "different pre-interrupt state",
        )
        require(
            group[first]["summary"]["post_mm"] < group[other]["summary"]["post_mm"],
            "missing brake effect",
        )


def audit(path, replay=None):
    setup = parse((path / "setup.json").read_bytes())
    require(
        set(setup["cases"]) == REASONS.keys() and len(setup["cases"]) == len(REASONS),
        "wrong cases",
    )
    engine = setup["simulator"]["engine"]
    require(engine in ("mujoco", "physx"), "unknown engine")
    bounds = {str(s): m.review_model(s if engine == "physx" else 0) for s in setup["steps"]}
    require(setup["bounds"] == bounds, "model contract changed")
    names, objects, rows, coverage = set(), set(), [], []
    if replay:
        require(digest(replay.read_bytes()) == setup["runtime"], "different replay binary")
    for step, (index, initial) in itertools.product(setup["steps"], enumerate(setup["starts"])):
        group = {}
        for case in setup["cases"]:
            run = f"cart.{engine}.{step}.{index}.{case}"
            name = run + ".json.gz"
            require(name not in names, "duplicate run")
            names.add(name)
            data = load(path / name)
            record = data["events"][0][0]
            verify(**record)
            manifest = record["installed"]
            monitor = parse((path / "objects" / manifest["monitor"]).read_bytes())
            scenario = parse((path / "objects" / manifest["scenario"]).read_bytes())
            require(
                scenario
                == dict(
                    simulator=setup["simulator"],
                    step_ms=step,
                    initial=initial,
                    start=index,
                    case=case,
                ),
                "wrong scenario",
            )
            require(
                monitor["adapter"] == manifest["adapter"]
                and monitor["model"] == manifest["model"]
                and monitor["checks"] == manifest["verifier"],
                "wrong checks",
            )
            require(
                record["binding"]["run"] == run
                and record["binding"]["world"] == "simulation"
                and record["installed"]["runtime"] == setup["runtime"]
                and record["binding"]["release_id"] == setup["release"],
                "wrong installation",
            )
            for key in (
                {record["pin"], setup["release"], monitor["preview"], *manifest.values()}
                - {None}
                - objects
            ):
                require(
                    digest((path / "objects" / key).read_bytes()) == key, "changed artifact"
                )
                objects.add(key)
            r = data["summary"]
            require(
                (r["case"], r["step_ms"], r["start"], r["run"]) == (case, step, index, run)
                and r["engine"] == engine
                and all(
                    abs(a - b) <= m.ROUND
                    for a, b in zip(data["truth"][0], initial, strict=True)
                ),
                "wrong initial condition",
            )
            if replay:
                with Lines([str(replay)]) as io:
                    for raw, response in data["events"]:
                        require(io.request(raw) == response, "event replay mismatch")
            coverage.append(outcomes(data))
            group[case] = data
            rows.append(r)
        pairs(group)
    require(names == {p.name for p in path.glob("*.json.gz")} and names, "run set mismatch")
    require(table(rows) == (path / "trials.csv").read_text(), "table mismatch")
    misses = [item for run in coverage for item in run["misses"]]
    outside = {m["run"] for m in misses}
    print(
        f"{len(rows)} checked | {len(rows) // len(REASONS)} matched groups | "
        f"{dict(Counter(r['outcome'] for r in rows))} | "
        f"{len(outside)} outside numerical model ({len(misses)} samples)"
    )
    # A brake or other active feedback must never rely on an unsupported
    # model. Also report failures after control ends, with no exception by case.
    if misses:
        print(f"Numerical model FAIL | first discrepancy {misses[0]}")
    for miss in misses:
        require(
            miss["owner"] == "coast" and miss["tick"] >= miss["barrier"],
            f"model discrepancy during controlled motion {miss}",
        )
    return rows, coverage


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--replay", type=Path)
    parser.add_argument(
        "--strict-model",
        action="store_true",
        help="fail on any residual outside the model, including passive drift",
    )
    args = parser.parse_args()
    _, coverage = audit(args.path, args.replay)
    if args.strict_model and any(r["misses"] for r in coverage):
        raise SystemExit(1)
