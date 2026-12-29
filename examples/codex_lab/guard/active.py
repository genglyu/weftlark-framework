"""Let an approved monitor actually ask via the Rust gate in a new SDK run.

After asking this grant ends. Alternate handovers are *separate* MuJoCo
experiments; a request is never treated as permission to issue a correction.
"""

import argparse
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

from examples import roboharness_probe
from examples.authoring import bench, judge, policy, study
from weftlark.lock import Archive, canonical, digest, parse, require
from weftlark.sim.native import Action, Assessment, Attention, Reading, Run
from weftlark.sim.roboharness import JointPosition

from .. import watch
from . import decisions, design, first, motion, sandbox

SLOTS = ("separate", *sandbox.CONTENDERS)


def behavior(store, raw, slot, *, verify=False):
    def retain(data):
        if verify:
            require(store.read(digest(data)) == data, "missing_source")
            return digest(data)
        return store.put(data)

    code = {
        p.name: retain(p.read_bytes())
        for p in (
            Path(__file__),
            Path(decisions.__file__),
            Path(policy.__file__),
            Path(motion.__file__),
            Path(sandbox.__file__),
            Path(sandbox.__file__).with_name("worker.py"),
        )
    }
    record = Path(watch.__file__).read_bytes() if slot == "separate" else sandbox.source(slot)
    code["monitor"] = retain(record)
    return bench.behavior(raw) | dict(monitor=canonical(code), skill=canonical(code))


def episode(store, case, name, table, proc, slot):
    scene = dict(load=case.load, goal=case.goal, fault="none", treatment=asdict(case))
    config = bench.config() | dict(revision=f"guard.{slot}.1")
    parts = behavior(store, canonical(table), slot)
    release = store.publish(config, parts)
    schedule = decisions.commands(table, case.goal)
    noise = motion.offsets(case)
    readings, samples, writes, answers, events = [], [], [], [], []
    decisions_made = []
    ev, xml = bench.plant(case.sdk, scene)
    try:
        spec = canonical(ev.robot_spec)
        env = bench.environment(store, scene, xml, spec)
        pin = store.prepare(release, config, env, world="simulation", run=name)
        with TemporaryDirectory() as tmp, roboharness_probe.client_for(Path(tmp), ev) as client:
            binding = JointPosition(client, config, approved_spec=spec)

            def sense(now):
                biases = noise[now // policy.TICK]
                q = binding.sense(now).values
                return Reading(tuple(x + y for x, y in zip(q, biases, strict=True)), now)

            def decide(now, reading):
                i = now // policy.TICK
                require(i == len(writes) == len(readings), "other_clock")
                point = None if reading is None else list(reading.values)
                readings.append(point)
                flags = None
                if proc is not None and decisions.forced(i, point, case.goal) not in {
                    "no_state",
                    "travel",
                }:
                    packet = sandbox.packet(case.goal, schedule, readings)
                    flags = sandbox.call(proc, packet)[:2]
                    answers.append(flags)
                choice = decisions.decide(slot, case.goal, readings, flags)
                decisions_made.append(choice)
                if choice.interrupted:
                    return Attention(choice.reason, 22 * policy.TICK)
                return Action(tuple(schedule[i]), now + 2 * policy.TICK)

            def apply(values, seq):
                require(list(values) == schedule[seq - 1], "other_command")
                ev.data.qfrc_applied[:] = motion.external(case, seq - 1)
                require(binding.apply(values, seq) and ev._steps == seq, "unconfirmed_step")
                writes.append(list(values))
                samples.append(motion.measure(ev.data))
                return True

            run = Run(
                store,
                pin,
                parts | env,
                task="move",
                goal="settle",
                generation=1,
                deadline_ns=23 * policy.TICK,
                lower=[a["min"] for a in config["axes"]],
                upper=[a["max"] for a in config["axes"]],
                sense=sense,
                decide=decide,
                apply=apply,
                barrier=binding.barrier,
                audit=events.append,
            )
            for i in range(policy.STEPS):
                run.step(i, policy.TICK / 1e9)
                if run.requests:
                    break
            n = len(samples)
            require(run.dispatched == run.receipts == ev._steps == n, "missing_receipt")
            require(binding.done == (n == policy.STEPS), "wrong_completion")
    finally:
        ev.close()
    grade = judge.grade(samples, case.goal)
    result = run.complete(
        n,
        Assessment(
            n * policy.TICK, True, grade["target"], grade["constraints"], grade["history"]
        ),
        paused_on_ask=bool(run.requests),
    )
    return dict(
        pin=pin,
        log=events,
        q=readings,
        writes=writes,
        truth=samples,
        answers=answers,
        practice=decisions_made[-1].practice,
        requests=run.requests,
        result=result,
    )


def check(store, trace, case, name, table, expected, slot):
    ref = expected["reference"]
    decision = expected["exits"][slot]
    n = decision["tick"]
    ask = decision["reason"]
    binding = parse(store.read(trace["pin"]))
    release = parse(store.read(binding["release_id"]))
    parts = behavior(store, canonical(table), slot, verify=True)
    require(
        binding["world"] == "simulation"
        and binding["run"] == name
        and binding["configure"] == bench.config() | dict(revision=f"guard.{slot}.1")
        and store.read(binding["artifacts"]["scenario"])
        == canonical(dict(load=case.load, goal=case.goal, fault="none", treatment=asdict(case)))
        and all(
            release["artifacts"][k] == (digest(v) if v is not None else None)
            for k, v in parts.items()
        ),
        "other_grant",
    )
    for key in binding["artifacts"].values():
        store.read(key)
    require(
        trace["result"] == motion.outcome(judge.grade(ref["truth"][:n], case.goal))
        and trace["q"] == ref["q"][: n + int(bool(ask))]
        and trace["answers"] == expected["answers"].get(slot, [])[: len(trace["q"])]
        and trace["practice"] is decision["practice"]
        and trace["writes"] == ref["writes"][:n]
        and trace["truth"] == ref["truth"][:n]
        and trace["requests"] == ([ask] if ask else []),
        "changed_exit_or_trajectory",
    )
    events = trace["log"]
    require(
        all(e["pin"] == trace["pin"] for e in events)
        and events[0]["op"] == "delegate"
        and events[-1]["outcome"] == trace["result"]
        and events[-3]["sampled_ns"] == n * policy.TICK
        and events[-3]["exited"] is True,
        "wrong_verification",
    )
    idx = 1
    for i, q in enumerate(trace["q"]):
        packet = events[idx : idx + 4]
        sample = packet[0]
        require(
            sample["op"] == "observe"
            and sample["sample"] == i + 1
            and sample["values"] == q
            and sample["now"] == sample["sampled_ns"] == i * policy.TICK,
            "sample_mismatch",
        )
        if i == n:
            require(
                packet[1]["op"] == "ask"
                and packet[1]["reason"] == ask
                and packet[1]["now"] == i * policy.TICK,
                "ask_mismatch",
            )
            idx += 2
        else:
            require(
                [e["op"] for e in packet[1:]] == ["propose", "commit", "ack"]
                and all(e["seq"] == i + 1 and e["now"] == i * policy.TICK for e in packet[1:])
                and packet[1]["values"] == packet[2]["values"] == trace["writes"][i],
                "write_mismatch",
            )
            idx += 4
    require(
        [e["op"] for e in events[idx:]] == ["finish", "effect", "verify", "exit"],
        "unexpected_event",
    )


def verify(root, sdk, source=None, slot="a1"):
    from contextlib import nullcontext

    folder = root / sdk / f"active-{slot}"
    if source:
        folder.mkdir()
        bench.setup(source, sdk)
    store = Archive(folder / "objects")
    rows = first.read(root, sdk)
    tables = design.memories()[sdk]
    saved = [] if source else study.load(folder, "episodes.json")
    if not source:
        require(len(saved) == len(rows), "wrong_episode_count")
    stats = dict(episodes=len(rows), requests=0, writes=0, success=0, failure=0, unknown=0)
    with (
        sandbox.start(slot) if source and slot in sandbox.CONTENDERS else nullcontext() as proc
    ):
        for i, (case, expected) in enumerate(rows):
            name = f"guard.{sdk}.{slot}.{i}"
            table = tables[case.group]
            if source:
                record = episode(store, case, name, table, proc, slot)
                saved.append(store.put(canonical(record)))
            trace = parse(store.read(saved[i]))
            check(store, trace, case, name, table, expected, slot)
            stats[trace["result"]] += 1
            stats["requests"] += len(trace["requests"])
            stats["writes"] += len(trace["writes"])
    if source:
        study.save(folder, "episodes.json", saved)
    return stats


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("source", type=Path)
    cli.add_argument("sdk", choices=design.SDKS)
    args = cli.parse_args()
    for slot in SLOTS:
        print(args.sdk, slot, verify(args.root, args.sdk, args.source, slot), flush=True)
