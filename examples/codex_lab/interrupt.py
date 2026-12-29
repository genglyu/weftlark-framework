"""One real Codex request alongside a paced MuJoCo loop. Simulation only."""

import argparse
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import mujoco

from examples.attention import bench, player
from examples.visual import arm
from weftlark import codex
from weftlark.lock import Archive, Refusal, canonical, digest, parse, require
from weftlark.sim.native import Assessment, Attention, DeadlineExpired, Reading, Run
from weftlark.sim.residual import Monitor

TICK = arm.PERIOD
SEED = 12201
WRITES = 10
PROMPT = """Calibrate a simulated arm from two time-ordered RGB frames. The yellow
base is fixed. Track the vector from the yellow base to the GREEN elbow, not
the pink tip. A positive shoulder increment of 350 mrad was just commanded.
In this calibration only, the two possible installations are positive
(counterclockwise on the screen for this command) or negative (clockwise).
No external load or failed motor is present in this calibration. The elbow
hinge can rotate independently. Which shoulder mapping fits the observed motion?
If the frames do not resolve this, return unclear. Give a hypothesis only.
"""
HINTS = ("positive", "negative", "unclear")
SCHEMA = dict(
    type="object",
    properties=dict(mapping=dict(type="string", enum=list(HINTS))),
    required=["mapping"],
    additionalProperties=False,
)


def validate(answer):
    require(
        isinstance(answer, dict)
        and answer.keys() == {"mapping"}
        and answer["mapping"] in HINTS,
        "invalid_mapping",
    )
    return answer["mapping"]


def receive(future, job, current):
    """A failed helper cannot interrupt the tick loop or keep the grant alive."""
    try:
        reply = future.result()
    except Exception:
        # The worker boundary includes a local executable, I/O, JSON and timeouts.
        # Do not place its output or exception text in the evidence record.
        return None, None, "advisor_error"
    if not isinstance(reply, codex.Response):
        return None, None, "invalid_response"
    try:
        mapping = job.take(reply, current=current, validate=validate)
    except Refusal as exc:
        # This branch is solely for reporting a late or invalid answer.
        try:
            observed = validate(parse(reply.payload))
        except (ValueError, RecursionError):
            observed = None
        return reply, observed, str(exc)
    except (ValueError, RecursionError):
        return reply, None, "invalid_response"
    return reply, mapping, None


def trial(directory, seconds):
    """Control owns Run and the clock. The worker has only a single telemetry snapshot."""
    directory.mkdir(parents=True, exist_ok=False)
    store = Archive(directory / "objects")
    scene = bench.Scene(SEED, "reversed", probe_allowed=False)
    initial, xml = scene.setup()
    plant = bench.Plant(scene, initial, xml)
    config = arm.configure(initial) | dict(
        skill="attention", criterion="visual_settle", revision="1"
    )
    parts, env, models = bench.artifacts(store, scene, xml, plant)
    budget = seconds * 1_000_000_000
    require(budget % TICK == 0 and seconds in (1, 60), "invalid_budget")
    parts["planner"] = canonical(
        dict(
            interface=store.put(Path(codex.__file__).read_bytes()),
            prompt=PROMPT,
            schema=SCHEMA,
            budget_ns=budget,
        )
    )
    env["transport"] = Path(__file__).read_bytes()
    env["scenario"] = canonical(
        dict(scene=parse(env["scenario"]), seconds=seconds, writes=WRITES)
    )
    release = store.publish(config, parts)
    pin = store.prepare(
        release, config, env, world="simulation", run=f"codex.interrupt.{seconds}"
    )
    log, photos, history = [], [], []
    monitor = Monitor(store, log.append)
    source = dict(
        clock=config["clock"], stream=arm.CAMERA, calibration=digest(env["calibration"])
    )
    local = player.Player("ask", initial, monitor, source, models)

    def sense(now):
        png = plant.image(renderer, now // TICK)
        photos.append(png)
        local.observe(now, png)
        return Reading(
            tuple(round(float(x) * 1e6) for x in plant.data.qpos),
            now,
            clear=local.points is not None,
        )

    def decide(now, reading):
        proposal = local.decide(now)
        if isinstance(proposal, Attention):
            return Attention(proposal.reason, now + budget)
        return proposal

    def apply(values, seq):
        plant.data.ctrl[:] = [q / 1e6 for q in values]
        require(
            tuple(round(float(x) * 1e6) for x in plant.data.ctrl) == values, "wrong_setpoint"
        )
        local.applied(values, seq)
        return True

    max_ticks = arm.LIMIT + budget // TICK
    run = Run(
        store,
        pin,
        parts | env,
        task="reach",
        goal="align",
        generation=1,
        deadline_ns=(max_ticks + budget // TICK + 1) * TICK,
        lower=[a["min"] for a in config["axes"]],
        upper=[a["max"] for a in config["axes"]],
        sense=sense,
        decide=decide,
        apply=apply,
        barrier=lambda cause: log.append(dict(op="hold", pin=pin, now=run.now, reason=cause)),
        audit=monitor,
        review=lambda now, reading, hint: (
            reading.clear and reading.sampled_ns == now and local.review(now, hint)
        ),
    )

    def context():
        return canonical(
            dict(
                pin=run.pin,
                task="reach",
                generation=1,
                request=len(run.requests),
                seq=run.receipts,
                phase=run.status[0],
                frames=[digest(p) for p in photos],
            )
        )

    job = future = answer = gate = mapping = None
    expired = False
    with ThreadPoolExecutor(max_workers=1) as worker:
        with mujoco.Renderer(plant.model, 480, 512) as renderer:
            start = time.monotonic_ns()
            stop_ns = start + TICK + budget
            for i in range(max_ticks + 1):
                # Physical time is advanced in fixed steps. Pace their start
                # against a monotonic clock, independent of the worker.
                target = start + i * TICK
                remaining = target - time.monotonic_ns()
                if remaining > 0:
                    time.sleep(remaining / 1e9)
                if run.receipts == WRITES or i == max_ticks:
                    break
                plant.before(i)
                if future is not None and future.done() and gate is None:
                    answer, mapping, gate = receive(future, job, context)
                    if gate is None:
                        if time.monotonic_ns() >= stop_ns or target >= stop_ns:
                            gate = "late_advice"
                        elif mapping == "unclear":
                            gate = "abstained"
                        else:
                            run.offer(pin, 1, mapping)
                            gate = "offered"
                tick_start = time.monotonic_ns() - start
                try:
                    run.step(i, TICK / 1e9)
                except DeadlineExpired:
                    expired = True
                    break
                if run.requests and future is None and gate is None:
                    eligible = (
                        i == 1
                        and run.requests == ["motion_conflict"]
                        and run.receipts == 1
                        and local.motion is not None
                        and local.motion.delta[0] == 350
                        and len(photos) == 2
                    )
                    snapshot = context()
                    remaining = stop_ns - time.monotonic_ns()
                    if not eligible:
                        gate = "unsupported_observation"
                    elif remaining <= 0:
                        gate = "missed_dispatch"
                    else:
                        job = codex.Request(
                            snapshot, PROMPT, SCHEMA, tuple(photos), budget_ns=remaining
                        )
                        try:
                            future = worker.submit(job.invoke)
                        except RuntimeError:
                            gate = "advisor_error"
                history.append(
                    plant.advance()
                    | dict(
                        seq=run.receipts,
                        phase=run.status[0],
                        tick_ns=tick_start,
                        ctrl=plant.data.ctrl.tolist(),
                    )
                )
            n = len(history)
            final = None
            if not expired and monitor.current is not None:
                plant.before(n)
                local.observe(n * TICK, plant.image(renderer, n))
                final = local.compare(n * TICK)[0]
        stopped = time.monotonic_ns() - start
        measured = round(plant.data.time * 1e9)
        require(
            measured == n * TICK and n == run.index and run.receipts == run.dispatched,
            "bad_clock",
        )
        if expired:
            run.exit_expired(n, sampled_ns=measured, exited=True)
        else:
            complete = (
                run.receipts == WRITES and final == "consistent" and run.status[0] == "running"
            )
            score = arm.score(history, completed=complete, moved=True)
            run.complete(
                n, Assessment(measured, True, score, "pass", "pass" if complete else "unknown")
            )
        require(run.status[0] == "closed" and run.requests, "bad_end")
        # No further steps after the simulator exit. A slow answer can only
        # become an offline observation about latency, never a new command.
        if gate is None:
            answer, mapping, gate = receive(future, job, context)
            require(gate is not None, "accepted_after_exit")

    def times(op):
        return [e["now"] // TICK for e in log if e["op"] == op]

    row = dict(
        seconds=seconds,
        seed=SEED,
        pin=pin,
        ticket=job.ticket if job else None,
        elapsed_ns=answer.elapsed_ns if answer else None,
        worker_budget_ns=job.budget if job else None,
        stopped_ns=stopped,
        mapping=mapping,
        frames=[digest(p) for p in photos[:2]],
        gate=gate,
        events=answer.events if answer else (),
        usage=answer.usage if answer else {},
        requests=run.requests,
        ask=times("ask"),
        advise=times("advise"),
        resume=times("resume"),
        writes=times("commit"),
        ticks=n,
        outcome=run.status[2],
        cause=run.status[1],
        tail=history[-2:],
    )
    key = store.put(canonical(dict(row=row, history=history, events=log)))
    (directory / "receipt.json").write_bytes(canonical(row | dict(evidence=key)))
    return row


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory", type=Path)
    cli.add_argument("--live", action="store_true", required=True)
    args = cli.parse_args()
    for wait in (1, 60):
        r = trial(args.directory / str(wait), wait)
        print(
            wait,
            r["elapsed_ns"],
            r["mapping"],
            r["gate"],
            r["advise"],
            r["writes"],
            r["outcome"],
            flush=True,
        )
