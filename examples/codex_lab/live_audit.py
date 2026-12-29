"""Reconstruct both measured calibration runs without a model or a wall-clock wait.

The compact fixture retains action times and hashes. The original local archive
can also be checked, including every event, photograph, tick and actuator value.
"""

import argparse
import json
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import mujoco

from examples.attention import bench, player, replay
from examples.visual import arm
from weftlark import codex
from weftlark.lock import Archive, canonical, digest, parse, require
from weftlark.sim.native import Action, Attention

from . import interrupt as live
from .package import FIXTURE

TICK = live.TICK
RECORD = FIXTURE / "interrupt.json"


class Recorder(replay.Trace):
    """Reuse the independent Python prediction and write checker."""

    def audit(self, event):
        self.events.append(event)


def fingerprint(value):
    return digest(canonical(value))


def compact(directory, seconds):
    """Validate the original host timing and remove all trajectories before export."""
    store = Archive(directory / "objects")
    row = parse((directory / "receipt.json").read_bytes())
    record = parse(store.read(row["evidence"]))
    history = record["history"]
    require(
        row["seconds"] == seconds
        and row["ticks"] == len(history)
        and row["tail"] == history[-2:]
        and canonical(row) == canonical(record["row"] | dict(evidence=row["evidence"])),
        "changed_receipt",
    )
    pin = parse(store.read(row["pin"]))
    release = parse(store.read(pin["release_id"]))
    planner = parse(store.read(release["artifacts"]["planner"]))
    require(
        planner
        == dict(
            interface=planner["interface"],
            prompt=live.PROMPT,
            schema=live.SCHEMA,
            budget_ns=seconds * 10**9,
        ),
        "wrong_planner",
    )
    scene = bench.Scene(live.SEED, "reversed", probe_allowed=False)
    initial, xml = scene.setup()
    plant = bench.Plant(scene, initial, xml)
    parts, env, _ = bench.artifacts(replay.Checked(store), scene, xml, plant)
    parts["planner"] = canonical(planner)
    store.read(planner["interface"])
    env["transport"] = store.read(pin["artifacts"]["transport"])
    env["scenario"] = canonical(
        dict(scene=parse(env["scenario"]), seconds=seconds, writes=live.WRITES)
    )
    store.inspect(row["pin"], parts | env)
    require(
        pin["world"] == "simulation"
        and pin["run"] == f"codex.interrupt.{seconds}"
        and pin["configure"]
        == arm.configure(initial)
        | dict(skill="attention", criterion="visual_settle", revision="1"),
        "wrong_arm",
    )
    stamps = [item.pop("tick_ns") for item in history]
    require(
        all(type(t) is int and t >= i * TICK for i, t in enumerate(stamps))
        and stamps == sorted(stamps)
        and stamps[-1] < row["stopped_ns"]
        and stamps[1] <= TICK + seconds * 10**9 - row["worker_budget_ns"],
        "clock_mismatch",
    )
    for event in record["events"]:
        if event["op"] == "camera":
            store.read(parse(store.read(event["basis"]))["rgb"])
        if event["op"] == "compare":
            store.read(event["packet"])
            store.read(event["prediction"])
    return row | dict(
        interface=planner["interface"],
        transport=pin["artifacts"]["transport"],
        offered_ns=stamps[row["advise"][0]] if row["advise"] else None,
        max_lag_ns=max(t - i * TICK for i, t in enumerate(stamps)),
        trajectory=fingerprint(history),
        ledger=fingerprint(record["events"]),
        tail=[dict(error_mm=r["error_mm"], speed_rad_s=r["speed_rad_s"]) for r in history[-2:]],
    )


@contextmanager
def images(plant, row, directory):
    """Re-render by default. An explicit archive can supply the exact original pixels."""
    if directory is None:
        with mujoco.Renderer(plant.model, 480, 512) as renderer:
            yield lambda i: plant.image(renderer, i)
        return
    store = Archive(directory / "objects")
    events = parse(store.read(row["evidence"]))["events"]
    frames = {}
    for event in events:
        if event["op"] == "camera":
            view = parse(store.read(event["basis"]))
            step = view["step"]
            require(
                view["pin"] == event["pin"] == row["pin"]
                and step * TICK == view["time_ns"] == event["now"]
                and step not in frames,
                "wrong_photo",
            )
            frames[step] = store.read(view["rgb"])
    yield frames.pop
    require(not frames, "unused_photo")


def verify(row, store, seconds, directory=None):
    """Replay from the snapshot and observed delivery tick, never a saved action."""
    scene = bench.Scene(live.SEED, "reversed", probe_allowed=False)
    initial, xml = scene.setup()
    plant = bench.Plant(scene, initial, xml)
    _, env, models = bench.artifacts(store, scene, xml, plant)
    pin = row["pin"]
    trace = Recorder(store, pin, [])
    source = dict(clock="episode", stream=arm.CAMERA, calibration=digest(env["calibration"]))
    local = player.Player("ask", initial, trace, source, models)
    trace.event("delegate", task="reach", generation=1, goal="align")
    require(
        row["seed"] == live.SEED
        and row["seconds"] == seconds
        and row["ask"] == [1]
        and row["requests"] == ["motion_conflict"]
        and row["events"]
        == ["thread.started", "turn.started", "item.completed.agent_message", "turn.completed"],
        "wrong_trial",
    )
    due = TICK + seconds * 10**9
    issued = due - row["worker_budget_ns"]
    earliest = issued + row["elapsed_ns"]
    require(TICK <= issued < earliest and issued < due, "bad_dispatch_time")
    mapping = live.validate(dict(mapping=row["mapping"]))
    if seconds == 1:
        require(
            earliest > row["stopped_ns"] >= due
            and not row["advise"]
            and row["gate"] == "stale_context"
            and row["offered_ns"] is None,
            "late_reply_used",
        )
        offer = None
        n = due // TICK
    else:
        (offer,) = row["advise"]
        require(
            type(offer) is int
            and offer > 1
            and row["gate"] == "offered"
            and max(offer * TICK, earliest) <= row["offered_ns"] < due
            and row["offered_ns"] < row["stopped_ns"]
            and (offer + 1) * TICK < due,
            "invalid_offer",
        )
        n = offer + 2 + live.WRITES - 1
    require(row["ticks"] == n and row["stopped_ns"] >= n * TICK, "wrong_duration")
    require(
        row["resume"] == ([] if offer is None else [offer + 1])
        and row["writes"] == ([0] if offer is None else [0, *range(offer + 2, n)]),
        "wrong_order",
    )
    history, photos = [], []
    seq = sample = 0
    phase = "running"
    with images(plant, row, directory) as image:
        for i in range(n):
            trace.now = i * TICK
            plant.before(i)
            if phase == "waiting":
                if i == offer:
                    trace.event("advise", request=1, hint=mapping)
                    phase = "review"
            else:
                png = image(i)
                photos.append(png)
                local.observe(trace.now, png)
                sample += 1
                trace.event(
                    "observe",
                    sample=sample,
                    sampled_ns=trace.now,
                    error_ns=0,
                    clear=local.points is not None,
                    values=[round(float(x) * 1e6) for x in plant.data.qpos],
                )
                if phase == "review":
                    require(local.review(trace.now, mapping), "unsupported_advice")
                    trace.event("resume", request=1, sample=sample)
                    phase = "running"
                elif i == 1:
                    proposal = local.decide(trace.now)
                    require(
                        isinstance(proposal, Attention)
                        and proposal.reason == "motion_conflict"
                        and local.motion.delta[0] == 350,
                        "no_conflict",
                    )
                    trace.event("hold", reason=proposal.reason)
                    trace.event("ask", request=1, reason=proposal.reason, until_ns=due)
                    phase = "waiting"
                else:
                    action = local.decide(trace.now)
                    require(isinstance(action, Action), "missing_action")
                    seq += 1
                    trace.dispatch(action, seq, sample)
                    plant.data.ctrl[:] = [q / 1e6 for q in action.values]
                    local.applied(action.values, seq)
            history.append(
                plant.advance() | dict(seq=seq, phase=phase, ctrl=plant.data.ctrl.tolist())
            )
        trace.now = n * TICK
        if offer is None:
            require(seq == 1 and phase == "waiting" and trace.current is None, "after_expiry")
            result, cause = "unknown", "help_expired"
        else:
            plant.before(n)
            local.observe(trace.now, image(n))
            require(
                phase == "running"
                and seq == live.WRITES
                and local.compare(trace.now)[0] == "consistent"
                and all(r["error_mm"] <= 9 and r["speed_rad_s"] <= 0.04 for r in history[-2:]),
                "failed_replay",
            )
            result, cause = "success", "finished"
    trace.event("hold", reason=cause)
    if offer is None:
        trace.event("deadline", reason=cause)
    else:
        trace.event("finish")
    trace.event("effect", proof=1, sampled_ns=trace.now, error_ns=0, exited=True)
    if offer is not None:
        trace.event("verify", target="pass", constraints="pass", history="pass")
    trace.event("exit", outcome=result)
    frames = [digest(p) for p in photos[:2]]
    context = canonical(
        dict(
            pin=pin,
            task="reach",
            generation=1,
            request=1,
            seq=1,
            phase="waiting",
            frames=frames,
        )
    )
    job = codex.Request(
        context, live.PROMPT, live.SCHEMA, photos[:2], budget_ns=row["worker_budget_ns"]
    )
    require(row["frames"] == frames and row["ticket"] == job.ticket, "wrong_inputs")
    events = list(trace.events)
    for op, field in (("resume", "resume"), ("commit", "writes")):
        require(
            [e["now"] // TICK for e in events if e["op"] == op] == row[field], "wrong_order"
        )
    require(
        row["outcome"] == result
        and row["cause"] == cause
        and row["trajectory"] == fingerprint(history)
        and row["ledger"] == fingerprint(events)
        and row["tail"]
        == [dict(error_mm=r["error_mm"], speed_rad_s=r["speed_rad_s"]) for r in history[-2:]],
        "trace_mismatch",
    )


def check(rows, recorded=None):
    require(rows[0]["frames"] == rows[1]["frames"], "different_inputs")
    with TemporaryDirectory() as temp:
        for row, seconds in zip(rows, (1, 60), strict=True):
            directory = None if recorded is None else recorded / str(seconds)
            verify(row, Archive(Path(temp) / str(seconds)), seconds, directory)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--archive", type=Path, help="Original local interrupt directory")
    cli.add_argument(
        "--recorded-frames",
        action="store_true",
        help="Read original PNGs from the archive instead of re-rendering",
    )
    cli.add_argument("--export", action="store_true")
    args = cli.parse_args()
    if args.archive:
        rows = [compact(args.archive / str(s), s) for s in (1, 60)]
    else:
        require(not args.export and not args.recorded_frames, "missing_archive")
        rows = parse(RECORD.read_bytes())
    check(rows, args.archive if args.recorded_frames else None)
    if args.export:
        print(json.dumps(rows, sort_keys=True, indent=2))
    else:
        require(canonical(rows) == canonical(parse(RECORD.read_bytes())), "changed_record")
        mode = "recorded images" if args.recorded_frames else "re-rendered images"
        print("Replayed both interventions, commands and verdicts with", mode)
