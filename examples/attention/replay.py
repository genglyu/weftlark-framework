"""Check a complete trial without running the Rust gate or the online monitor.

Rebuild every frame and trajectory. Replay the pinned player, separately
reconstruct the scheduling and write sequence and use the Python checker.
"""

import math
from collections import deque
from dataclasses import asdict

import mujoco

from examples.visual import arm
from weftlark import residual
from weftlark.lock import canonical, digest, parse, require
from weftlark.sim.native import Action, Attention

from . import bench, feedback, player
from .bench import TICK


class Checked:
    """Look up existing bytes. Verification never fills a missing object."""

    def __init__(self, store):
        self.read = store.read

    def put(self, data):
        key = digest(data)
        require(self.read(key) == data, "changed_object")
        return key


class Trace:
    def __init__(self, archive, pin, events):
        self.archive, self.pin, self.events = archive, pin, deque(events)
        self.owner = dict(pin=pin, task="reach", generation=1)
        self.current = self.write = None
        self.now = 0

    def audit(self, event):
        require(
            self.events and canonical(self.events.popleft()) == canonical(event),
            "unexpected_event_" + event["op"],
        )

    def event(self, op, **fields):
        self.audit(dict(pin=self.pin, now=self.now, op=op, **fields))

    def register(self, prediction, now):
        require(self.current is None and now == self.now, "duplicate_prediction")
        self.current = self.archive.put(canonical(prediction))
        self.event("predict", prediction=self.current)

    def dispatch(self, action, seq, sample):
        values = action.values
        require(self.current is not None and self.write is None, "missing_prediction")
        self.event(
            "propose", seq=seq, sample=sample, expires_ns=self.now + 2 * TICK, values=values
        )
        self.event("commit", seq=seq, ends_ns=self.now + TICK, values=values)
        self.event("ack", seq=seq)
        self.write = self.owner | dict(
            prediction=self.current,
            seq=seq,
            action=digest(canonical(values)),
            at_ns=str(self.now),
            ends_ns=str(self.now + TICK),
            ack_ns=str(self.now),
        )

    def compare(self, key, frame, now):
        require(key == self.current and self.write and now == self.now, "bad_comparison")
        raw = canonical(
            dict(
                prediction=parse(self.archive.read(key)),
                current=key,
                now_ns=str(now),
                write=self.write,
                frame=frame,
            )
        )
        verdict = residual.check(raw)
        require(verdict["error"] is None, "invalid_comparison")
        state, reason = verdict["state"], verdict["reason"]
        self.event(
            "compare", prediction=key, packet=self.archive.put(raw), state=state, reason=reason
        )
        if state != "pending":
            self.current = self.write = None
        return state, reason

    def hold(self, reason, seq, terminal):
        self.event("hold", reason=reason, seq=seq)
        if self.current is not None:
            self.event("discard_prediction", prediction=self.current, reason=terminal)
            self.current = self.write = None


def verify(store, row, scene, learned=None):
    archive = Checked(store)
    initial, xml = scene.setup()
    plant = bench.Plant(scene, initial, xml)
    parts, env, models = bench.artifacts(archive, scene, xml, plant, learned)
    pin = row["pin"]
    checked = store.inspect(pin, parts | env)
    binding = checked["binding"]
    expected = arm.configure(initial) | dict(
        skill="attention", criterion="visual_settle", revision="1"
    )
    parent = parse(learned)["parent"] if learned is not None else None
    require(
        binding["world"] == "simulation"
        and binding["run"] == row["name"]
        and binding["configure"] == expected
        and binding["release_id"] == row["release"]
        and checked["release"]["parent"] == parent,
        "wrong_binding",
    )
    record = parse(store.read(row["evidence"]))
    events = record["events"]
    if not scene.probe_allowed:
        require(
            not any(e["op"] in ("initial_probe", "test_direction", "retest") for e in events),
            "unpermitted_test",
        )
    t = Trace(archive, pin, events)
    t.event("delegate", task="reach", generation=1, goal="align")
    source = dict(
        clock="episode", stream=arm.CAMERA, calibration=archive.put(env["calibration"])
    )
    policy = player.Player(
        scene.policy, initial, t, source, models, learned, probe_allowed=scene.probe_allowed
    )
    seq = sample = 0
    history, asks = [], []
    phase = "running"
    due = hint = until = final = None
    with mujoco.Renderer(plant.model, 480, 512) as renderer:
        for i in range(arm.LIMIT + 1):
            t.now = i * TICK
            if i < arm.LIMIT and due == i:
                t.event("queued", request=len(asks), hint=hint)
            if phase != "running" and t.now >= until:
                phase = "expired"
                break
            plant.before(i)
            if i == arm.LIMIT:
                if t.current is not None:
                    policy.observe(t.now, plant.image(renderer, i))
                    final = policy.compare(t.now)[0]
                break
            if phase == "waiting":
                if due == i:
                    t.event("advise", request=len(asks), hint=hint)
                    phase = "review"
            else:
                png = plant.image(renderer, i)
                policy.observe(t.now, png)
                if png is not None:
                    sample += 1
                    t.event(
                        "observe",
                        sample=sample,
                        sampled_ns=t.now,
                        error_ns=0,
                        clear=policy.points is not None,
                        values=[round(float(x) * 1e6) for x in plant.data.qpos],
                    )
                if phase == "review":
                    if policy.points is not None and policy.review(t.now, hint):
                        t.event("resume", request=len(asks), sample=sample)
                        phase = "running"
                else:
                    proposal = policy.decide(t.now)
                    if isinstance(proposal, Action):
                        for old, value, (lo, hi) in zip(
                            policy.commanded, proposal.values, arm.BOUNDS, strict=True
                        ):
                            require(
                                lo * 1000 <= value <= hi * 1000
                                and abs(value - old * 1000) <= arm.INCREMENT * 1000,
                                "invalid_command",
                            )
                        seq += 1
                        t.dispatch(proposal, seq, sample)
                        plant.data.ctrl[:] = [x / 1e6 for x in proposal.values]
                        policy.applied(proposal.values, seq)
                    elif isinstance(proposal, Attention):
                        reason = proposal.reason
                        asks.append(reason)
                        until = t.now + feedback.HELP_TICKS * TICK
                        t.hold(reason, seq, "ask")
                        t.event("ask", request=len(asks), reason=reason, until_ns=until)
                        due = hint = None
                        if reason in ("motion_conflict", "unstable_support"):
                            hint = feedback.advise(
                                reason, policy.motion, scene.advice == "retest"
                            )
                            if scene.advice == "wrong":
                                hint = "positive" if policy.motion.assumed == 1 else "negative"
                            elif scene.advice in ("silence", "negative"):
                                hint = None if scene.advice == "silence" else "negative"
                            t.event(
                                "request_job",
                                request=len(asks),
                                hint=hint,
                                ready_tick=i + scene.delay,
                            )
                            if hint is not None:
                                due = i + scene.delay
                        phase = "waiting"
                    else:
                        require(
                            proposal is None and policy.recheck is not None, "unexplained_hold"
                        )
            # The commanded position persists during help, even if the arm moves.
            mujoco.mj_step(plant.model, plant.data, nstep=bench.SUBSTEPS)
            mujoco.mj_forward(plant.model, plant.data)
            tip = plant.data.site("R_tip_center").xpos[:2]
            history.append(
                dict(
                    error_mm=math.dist(tip, plant.data.mocap_pos[0, :2]) * 1000,
                    speed_rad_s=float(max(abs(plant.data.qvel))),
                    q_rad=plant.data.qpos.tolist(),
                    seq=seq,
                    phase=phase,
                )
            )
    require(canonical(history) == canonical(record["history"]), "wrong_trajectory")
    physical = "unknown"
    if len(history) == arm.LIMIT:
        stable = all(x["error_mm"] <= 9 and x["speed_rad_s"] <= 0.04 for x in history[-2:])
        physical = "pass" if stable else "fail"
    expired = phase == "expired"
    cause = "help_expired" if expired else "finished"
    t.hold(cause, seq, "deadline" if expired else "finish")
    if expired:
        t.event("deadline", reason=cause)
    else:
        t.event("finish")
    t.event("effect", proof=1, sampled_ns=t.now, error_ns=0, exited=True)
    result = "unknown"
    if not expired and seq:
        ok = phase == "running" and (scene.method == "visual" or final == "consistent")
        t.event(
            "verify",
            constraints="pass",
            history="pass" if ok else "unknown",
            target=physical if ok else "unknown",
        )
        if ok:
            result = "success" if physical == "pass" else "failure"
    t.event("exit", outcome=result)
    require(not t.events, "trailing_events")

    def ticks(op):
        return [e["now"] // TICK for e in events if e["op"] == op]

    summary = dict(
        name=row["name"],
        pin=pin,
        release=row["release"],
        scene=asdict(scene),
        result=result,
        cause=cause,
        physical=physical,
        asks=asks,
        commands=seq,
        ticks=len(history),
        resumes=ticks("resume"),
        recalls=ticks("recall"),
        contradictions=[
            e["now"] // TICK
            for e in events
            if e["op"] == "compare" and e["state"] == "contradicted"
        ],
    )
    require(
        canonical(summary) == canonical(record["row"])
        and canonical(row) == canonical(summary | dict(evidence=row["evidence"])),
        "wrong_summary",
    )
    return record
