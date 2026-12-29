"""Free-running synthetic bench. Physics advances on every simulated tick, even on help."""

import io
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

import mujoco
from PIL import Image

from examples.visual import aim, arm, exchange
from weftlark.lock import canonical, parse, require
from weftlark.sim import native, residual
from weftlark.sim.native import Assessment, DeadlineExpired, Reading, Run

from . import feedback, memory, player

TICK = arm.PERIOD
SUBSTEPS = 125


@dataclass(frozen=True)
class Scene:
    seed: int
    condition: str = "normal"
    method: str = "ask"
    delay: int = 1
    advice: str = "diagnose"
    blind: tuple = ()
    failure_at: int | None = None
    jump_at: int | None = 2
    load_ticks: int = 0
    probe_allowed: bool = True

    @property
    def policy(self):
        return "ask" if self.method in memory.CHECKS else self.method

    def setup(self):
        require(
            self.delay >= 1
            and self.advice in ("diagnose", "silence", "wrong", "negative", "retest"),
            "bad_schedule",
        )
        require(self.jump_at is None or 0 <= self.jump_at < arm.LIMIT - 1, "bad_jump")
        require(self.failure_at is None or 0 <= self.failure_at < arm.LIMIT, "bad_failure")
        require(all(0 <= i <= arm.LIMIT for i in self.blind), "bad_camera_loss")
        require(0 <= self.load_ticks <= arm.LIMIT, "bad_load")
        return arm.fixture(self.condition, self.seed + 1_000_000)


class Plant:
    def __init__(self, scene, initial, xml):
        self.scene = scene
        self.targets = arm.targets(scene.seed)
        self.model = mujoco.MjModel.from_xml_string(xml)
        self.data = mujoco.MjData(self.model)
        self.data.ctrl[:] = self.data.qpos[:] = [v / 1000 for v in initial]
        self.data.mocap_pos[0] = self.targets[0]
        require(round(self.model.opt.timestep * 1e9) * SUBSTEPS == TICK, "wrong_period")
        mujoco.mj_forward(self.model, self.data)

    def before(self, index):
        require(abs(self.data.time - index * TICK / 1e9) < 1e-9, "time_drift")
        if index == self.scene.jump_at:
            self.data.mocap_pos[0] = self.targets[1]
        # A finite external load on a normal shoulder. At kp=35
        # this can make +350 mrad resemble -350 mrad at the first sample.
        self.data.qfrc_applied[0] = -24.5 if index < self.scene.load_ticks else 0
        if index == self.scene.failure_at:
            # Disconnect the position loop but retain the physical damper.
            self.model.actuator_gainprm[0, 0] = 0
            self.model.actuator_biasprm[0, 1] = 0
        mujoco.mj_forward(self.model, self.data)

    def image(self, renderer, index):
        renderer.update_scene(self.data, camera=arm.CAMERA)
        rgb = renderer.render()
        if index in self.scene.blind:
            # A request can fail to deliver an image. No old pixels are substituted.
            return None
        out = io.BytesIO()
        Image.fromarray(rgb).save(out, format="PNG", compress_level=1)
        return out.getvalue()

    def advance(self):
        mujoco.mj_step(self.model, self.data, nstep=SUBSTEPS)
        return arm.measure(self)


def artifacts(store, scene, xml, plant, learned=None):
    import _weftlark

    def raw(module):
        return Path(module.__file__).read_bytes()

    def ref(module):
        return store.put(raw(module))

    models = {
        sign: store.put(canonical(dict(code=ref(feedback), sign=sign))) for sign in (-1, 1)
    }
    require((scene.method in memory.CHECKS) == (learned is not None), "wrong_memory")
    if learned is not None:
        require(parse(learned)["check"] == memory.CHECKS[scene.method], "wrong_confirmation")
    parts = dict(
        skill=canonical(
            dict(
                controller=ref(player),
                solver=ref(aim),
                exchange=ref(exchange),
                method=scene.policy,
                recall=ref(memory),
            )
        ),
        monitor=canonical(dict(monitor=ref(residual), feedback=ref(feedback))),
        model=canonical({str(k): v for k, v in models.items()}),
        verifier=raw(arm),
        planner=canonical(dict(code=ref(feedback), retest=scene.advice == "retest"))
        if scene.policy != "visual"
        else None,
        memory=learned,
        arbiter=None,
    )
    calibration = canonical(
        dict(
            camera=arm.CAMERA,
            position=plant.model.cam_pos[0].tolist(),
            rotation=plant.model.cam_quat[0].tolist(),
            fovy=float(plant.model.cam_fovy[0]),
            resolution=[480, 512],
        )
    )
    env = dict(
        runtime=raw(_weftlark),
        adapter=raw(native),
        transport=raw(sys.modules[__name__]),
        scenario=canonical(asdict(scene)),
        calibration=calibration,
        plant=canonical(
            dict(
                xml=store.put(xml.encode()),
                mujoco=mujoco.__version__,
                initial_targets=plant.targets,
            )
        ),
    )
    return parts, env, models


def trial(store, name, scene, learned=None):
    initial, xml = scene.setup()
    plant = Plant(scene, initial, xml)
    config = arm.configure(initial) | dict(
        skill="attention", criterion="visual_settle", revision="1"
    )
    parts, env, models = artifacts(store, scene, xml, plant, learned)
    parent = None
    if learned is not None:
        parent = store.publish(
            config,
            parts
            | dict(
                memory=None, planner=canonical(parse(parts["planner"]) | dict(retest=False))
            ),
        )
        require(parse(learned)["parent"] == parent, "wrong_parent")
    release = store.publish(config, parts, parent=parent)
    pin = store.prepare(release, config, env, world="simulation", run=name)
    logs, history = [], []
    monitor = residual.Monitor(store, logs.append)
    source = dict(
        clock=config["clock"], stream=arm.CAMERA, calibration=store.put(env["calibration"])
    )
    local = player.Player(
        scene.policy,
        initial,
        monitor,
        source,
        models,
        learned,
        probe_allowed=scene.probe_allowed,
    )

    def note(op, now, **fields):
        logs.append(dict(pin=pin, op=op, now=now, **fields))

    def sense(now):
        png = plant.image(renderer, now // TICK)
        local.observe(now, png)
        if png is None:
            return None
        # Only the Rust gate receives joint position measurements.
        return Reading(
            tuple(round(float(q) * 1e6) for q in plant.data.qpos),
            now,
            clear=local.points is not None,
        )

    def apply(values, seq):
        plant.data.ctrl[:] = [x / 1e6 for x in values]
        require(
            all(
                round(float(x) * 1e6) == v for x, v in zip(plant.data.ctrl, values, strict=True)
            ),
            "bad_receipt",
        )
        local.applied(values, seq)
        return True

    def hold(reason):
        # Passive hold by the installed position servos. No new ordinary command.
        note("hold", run.now, reason=reason, seq=run.receipts)

    run = Run(
        store,
        pin,
        parts | env,
        task="reach",
        goal="align",
        generation=1,
        deadline_ns=(arm.LIMIT + feedback.HELP_TICKS + 1) * TICK,
        lower=[a["min"] for a in config["axes"]],
        upper=[a["max"] for a in config["axes"]],
        sense=sense,
        decide=lambda now, reading: local.decide(now),
        apply=apply,
        barrier=hold,
        audit=monitor,
        review=lambda now, reading, hint: (
            reading.clear and reading.sampled_ns == now and local.review(now, hint)
        ),
    )
    job = None
    expired = False
    final_state = None
    with mujoco.Renderer(plant.model, 480, 512) as renderer:
        for i in range(arm.LIMIT):
            plant.before(i)
            if job is not None and job[0] == i:
                _, request, hint = job
                run.offer(pin, request, hint)
                note("queued", i * TICK, request=request, hint=hint)
                job = None
            n = len(run.requests)
            try:
                run.step(i, TICK / 1e9)
            except DeadlineExpired:
                expired = True
                break
            if len(run.requests) > n:
                reason = run.requests[-1]
                if reason in ("motion_conflict", "unstable_support"):
                    hint = feedback.advise(reason, local.motion, scene.advice == "retest")
                    if scene.advice == "wrong":
                        hint = "positive" if local.motion.assumed > 0 else "negative"
                    elif scene.advice == "negative":
                        hint = "negative"
                    elif scene.advice == "silence":
                        hint = None
                    note(
                        "request_job",
                        i * TICK,
                        request=n + 1,
                        ready_tick=i + scene.delay,
                        hint=hint,
                    )
                    if hint is not None:
                        job = (i + scene.delay, n + 1, hint)
            history.append(
                plant.advance()
                | dict(seq=run.dispatched, q_rad=plant.data.qpos.tolist(), phase=run.status[0])
            )
        if not expired and monitor.current is not None:
            # One final motion comparison. It cannot add a command or grant more time.
            plant.before(arm.LIMIT)
            local.observe(arm.LIMIT * TICK, plant.image(renderer, arm.LIMIT))
            final_state = local.compare(arm.LIMIT * TICK)[0]
    require(
        run.receipts == run.dispatched == local.seq and run.index == len(history),
        "bad_sequence",
    )
    n = len(history)
    # The step loop and rendering context have ended. Use the stopped
    # simulation's own clock to witness the final boundary, including expiry.
    stopped_ns = round(plant.data.time * 1e9)
    require(stopped_ns == n * TICK, "wrong_stop_time")
    completed = n == arm.LIMIT and run.status[0] == "running"
    physical = arm.score(history, completed=n == arm.LIMIT, moved=scene.jump_at is not None)
    # A terminal anomaly cannot append a corrective action. The independent
    # physical score survives even when the monitored task remains unresolved.
    resolved = completed and (scene.method == "visual" or final_state == "consistent")
    if not expired:
        try:
            run.complete(
                n,
                Assessment(
                    stopped_ns,
                    True,
                    physical if resolved else "unknown",
                    "pass" if run.dispatched else "unknown",
                    "pass" if resolved else "unknown",
                ),
            )
        except DeadlineExpired:
            expired = True
    if expired:
        run.exit_expired(n, sampled_ns=stopped_ns, exited=True)
    require(run.status[0] == "closed", "open_run")
    row = dict(
        name=name,
        pin=pin,
        release=release,
        scene=asdict(scene),
        result=run.status[2],
        cause=run.status[1],
        physical=physical,
        asks=run.requests,
        commands=run.dispatched,
        ticks=n,
        recalls=[e["now"] // TICK for e in logs if e["op"] == "recall"],
        resumes=[e["now"] // TICK for e in logs if e["op"] == "resume"],
        contradictions=[
            e["now"] // TICK
            for e in logs
            if e["op"] == "compare" and e["state"] == "contradicted"
        ],
    )
    return row | dict(
        evidence=store.put(canonical(dict(row=row, history=history, events=logs)))
    )
