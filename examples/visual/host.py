"""Interactive visual step lab. The clock is frozen while waiting for advice."""

import argparse
import io
import os
import secrets
import select
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from examples.authoring.bench import environment, setup
from examples.roboharness_probe import camera_client
from weftlark.lock import Archive, canonical, parse, require
from weftlark.sim.native import Action, Assessment, Attention, Run
from weftlark.sim.roboharness import JointPosition

from . import arm, exchange

TICK = arm.PERIOD


def terminal(folder, timeout):
    folder.mkdir()

    def respond(view, png):
        stem = folder / f"{view['step']:02}"
        stem.with_suffix(".png").write_bytes(png)
        stem.with_suffix(".json").write_bytes(canonical(view))
        print(canonical(view).decode(), flush=True)
        expires = time.monotonic() + timeout
        line = bytearray()
        while len(line) <= exchange.MAX_REPLY:
            remaining = expires - time.monotonic()
            if remaining <= 0 or not select.select([sys.stdin], [], [], remaining)[0]:
                return None
            data = os.read(sys.stdin.fileno(), exchange.MAX_REPLY + 1)
            if not data:
                return None
            line.extend(data)
            if b"\n" in line:
                break
        return bytes(line)

    return respond


def trial(
    store,
    name,
    seed,
    respond,
    *,
    moved,
    timeout=10,
    source="external",
    condition="normal",
    fixture_seed=None,
):
    import mujoco
    import numpy as np
    from PIL import Image

    initial, xml = arm.fixture(condition, fixture_seed)
    config = arm.configure(initial)
    positions = arm.targets(seed)
    host = Path(__file__).read_bytes()
    parts = dict(
        skill=Path(exchange.__file__).read_bytes(),
        monitor=host,
        verifier=Path(arm.__file__).read_bytes(),
        planner=None,
        model=None,
        memory=None,
        arbiter=None,
    )
    release = store.publish(config, parts)
    scene = dict(
        seed=seed,
        moved=moved,
        positions=positions,
        timeout=timeout,
        source=source,
        condition=condition,
        fixture_seed=fixture_seed,
    )
    log, history, frames = [], [], []
    commanded, finished = initial, False
    png = None
    with (
        TemporaryDirectory() as tmp,
        camera_client(Path(tmp), lambda: arm.evaluator(positions[0], xml, initial)) as (
            ev,
            client,
        ),
    ):
        spec = canonical(ev.robot_spec)
        require(ev.robot_spec["max_steps"] == arm.LIMIT, "unexpected_budget")
        env = environment(store, scene, xml, spec)
        env["plant"] = canonical(parse(env["plant"]) | {"host": store.put(host)})
        pin = store.prepare(release, config, env, world="simulation", run=name)
        binding = JointPosition(client, config, approved_spec=spec)

        def sense(now):
            nonlocal png
            sample, rgb = binding.sense_rgb(now, arm.CAMERA)
            png = (
                Path(tmp) / "perception/exteroception" / f"{arm.CAMERA}_rgb.png"
            ).read_bytes()
            with Image.open(io.BytesIO(png)) as image:
                require(image.mode == "RGB" and np.array_equal(image, rgb), "wrong_image")
            return sample

        def decide(now, reading):
            nonlocal finished
            view = exchange.expose(pin, now // TICK, commanded, png)
            require(store.put(png) == view["rgb"] and reading.sampled_ns == now, "wrong_view")
            frame = view["frame"]
            start = time.monotonic_ns()
            reply = respond(parse(canonical(view)), png)
            elapsed = time.monotonic_ns() - start
            record = dict(
                view=view,
                elapsed_ns=elapsed,
                # Retain enough bytes to reproduce even the oversized-message refusal.
                reply=store.put(reply[: exchange.MAX_REPLY + 1])
                if isinstance(reply, bytes)
                else None,
            )
            frames.append(record)
            try:
                target, finished = exchange.resolve(
                    reply, frame, commanded, elapsed_ns=elapsed, timeout_ns=timeout * 10**9
                )
            except ValueError as err:
                record["ask"] = str(err)
                return Attention(str(err), (arm.LIMIT + 2) * TICK)
            return Action(tuple(v * 1000 for v in target), now + 2 * TICK)

        def apply(values, seq):
            nonlocal commanded
            applied = binding.apply(values, seq)
            commanded = tuple(v // 1000 for v in values)
            return applied

        run = Run(
            store,
            pin,
            parts | env,
            task="reach",
            goal="align",
            generation=1,
            deadline_ns=(arm.LIMIT + 3) * TICK,
            lower=[a["min"] for a in config["axes"]],
            upper=[a["max"] for a in config["axes"]],
            sense=sense,
            decide=decide,
            apply=apply,
            barrier=binding.barrier,
            audit=log.append,
        )
        for i in range(arm.LIMIT):
            if moved and i == 2:
                ev.data.mocap_pos[0] = positions[1]
                mujoco.mj_forward(ev.model, ev.data)
            run.step(i, TICK / 1e9)
            if run.requests:
                break
            require(run.receipts == run.dispatched == ev._steps == i + 1, "lost_step")
            history.append(arm.measure(ev))
            if finished:
                break
        require(run.receipts == run.dispatched == ev._steps == len(history), "lost_step")
        require(binding.done == (run.dispatched == arm.LIMIT), "unexpected_end")

    complete = not run.requests and (finished or run.dispatched == arm.LIMIT)
    grade = arm.score(history, completed=complete, moved=moved)
    result = run.complete(
        run.dispatched,
        Assessment(
            run.dispatched * TICK,
            True,
            grade,
            "pass" if run.dispatched else "unknown",
            "pass" if complete else "unknown",
        ),
        paused_on_ask=bool(run.requests),
    )
    row = dict(
        run=name,
        seed=seed,
        moved=moved,
        condition=condition,
        fixture_seed=fixture_seed,
        release=release,
        pin=pin,
        source=source,
        commands=run.dispatched,
        asks=run.requests,
        result=result,
        tail=history[-2:],
    )
    evidence = store.put(canonical(dict(row=row, history=history, frames=frames, log=log)))
    return row | {"evidence": evidence}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--seed", type=int)
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--static", action="store_true")
    parser.add_argument(
        "--hidden-direction",
        action="store_true",
        help="randomize the simulated shoulder sign and disclose it only at exit",
    )
    args = parser.parse_args()
    require(0 < args.timeout <= 600, "invalid_timeout")
    setup(args.source, arm.SDK)
    args.output.mkdir(parents=True)
    store = Archive(args.output / "objects")
    seed = secrets.randbits(32) if args.seed is None else args.seed
    condition = secrets.choice(("normal", "reversed")) if args.hidden_direction else "normal"
    row = trial(
        store,
        "visual." + secrets.token_hex(8),
        seed,
        terminal(args.output / "public", args.timeout),
        timeout=args.timeout,
        moved=not args.static,
        source="interactive",
        condition=condition,
    )
    (args.output / "result.json").write_bytes(canonical(row))
    print(canonical(row).decode())


if __name__ == "__main__":
    main()
