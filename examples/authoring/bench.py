"""Private, synchronous Dex v1 lab. The author gets only exported observations."""

import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from examples import roboharness_probe
from weftlark.lock import canonical, parse, require
from weftlark.sim import native, roboharness
from weftlark.sim.native import Assessment, Run

from . import judge, policy
from .policy import STEPS, TICK

# SDK choice identifies the test fixture, not a model of either vendor's hand.
MASSES_G = {"SharpaWave": (80, 125), "ShadowHand": (155, 210)}
CHANNELS = ("R_slide0", "R_slide1")


def config():
    return dict(
        v="0.2",
        op="configure",
        resource="slides",
        profile="joint.v1",
        mode="position",
        clock="episode",
        epoch=1,
        floor=0,
        frame="bench",
        skill="position",
        revision="1",
        criterion="settle.1",
        context="fixture",
        tick_ns=str(TICK),
        ttl_ns=str(3 * TICK),
        inputs=[dict(name=n, unit="um") for n in CHANNELS],
        axes=[
            dict(
                name=f"R_servo{i}", unit="um", min=-18000, max=18000, max_step=18000, initial=0
            )
            for i in range(len(CHANNELS))
        ],
    )


def behavior(memory):
    local = Path(policy.__file__).read_bytes()
    return dict(
        skill=local,
        monitor=local,
        verifier=Path(judge.__file__).read_bytes(),
        memory=memory,
        planner=None,
        model=None,
        arbiter=None,
    )


def setup(source, sdk):
    """Resolve both original modules before constructing any trial."""
    src = source.resolve(strict=True)
    sdk_dir = src / "harness" / sdk / "robot_config"
    dex = src / "eval/dex"
    sys.path[:0] = [str(dex), str(sdk_dir)]
    from robot_sdk import RobotClient
    from sim.base import DexEpisodeEvaluator

    for cls, file in (
        (RobotClient, sdk_dir / "robot_sdk/client.py"),
        (DexEpisodeEvaluator, dex / "sim/base.py"),
    ):
        require(Path(sys.modules[cls.__module__].__file__).resolve() == file, "wrong_sdk")


def plant(sdk, scene):
    import mujoco
    from sim.base import DexEpisodeEvaluator, DexTask

    bodies, motors = [], []
    for i, (name, grams) in enumerate(zip(CHANNELS, MASSES_G[sdk], strict=True)):
        kg = grams * scene["load"] / 1e6
        gain = 0 if scene["fault"] == "unpowered" else (17, 23)[i]
        bodies.append(
            f'<body name="R_stage{i}" pos="0 {i * 0.1} 0">'
            f'<joint name="{name}" type="slide" axis="1 0 0" damping="{(0.22, 0.29)[i]}"/>'
            f'<geom type="box" size="0.01 0.01 0.01" mass="{kg}" '
            'contype="0" conaffinity="0"/></body>'
        )
        motors.append(
            f'<position name="R_servo{i}" joint="{name}" kp="{gain}" ctrlrange="-.02 .02"/>'
        )
    xml = (
        '<mujoco><option timestep="0.002" gravity="0 0 0"/><worldbody>'
        + "".join(bodies)
        + "</worldbody><actuator>"
        + "".join(motors)
        + "</actuator></mujoco>"
    )

    class Slides(DexTask):
        robot_id = "weftlark_slides"
        robot_prefixes = ("R_",)
        hand_family = "synthetic"
        camera_names = ()
        primary_camera = ""
        control_freq_hz = 20
        max_steps = STEPS
        substeps = 25

        def build_spec(self):
            return mujoco.MjSpec.from_string(xml)

        def init_sim(self, model, data):
            mujoco.mj_forward(model, data)
            return {}

        def check_success(self, model, data, tracker):
            # Never use evaluator termination as task acceptance.
            return False, {}

    return DexEpisodeEvaluator(Slides(), img_w=64, img_h=48), xml


def environment(store, scene, xml, spec):
    import _weftlark
    import mujoco
    from robot_sdk import client
    from sim import base

    def file(module):
        return store.put(Path(module.__file__).read_bytes())

    return dict(
        runtime=Path(_weftlark.__file__).read_bytes(),
        adapter=canonical(dict(gate=file(native), adapter=file(roboharness))),
        transport=canonical(dict(client=file(client), service=file(roboharness_probe))),
        plant=canonical(
            dict(
                xml=store.put(xml.encode()),
                mujoco=mujoco.__version__,
                evaluator=file(base),
                host=file(sys.modules[__name__]),
            )
        ),
        calibration=spec,
        scenario=canonical(scene),
    )


def run_trial(store, sdk, scene, name, release):
    """Open a fresh binding, execute the archived bytes, then score outside the player."""
    c = config()
    manifest = parse(store.read(release))
    parts = behavior(store.read(manifest["artifacts"]["memory"]))
    goal = scene["goal"]
    decide = policy.player(parts["memory"], goal)
    log, samples = [], []
    ev, xml = plant(sdk, scene)
    try:
        spec = canonical(ev.robot_spec)
        require(
            ev.robot_spec["max_steps"] == STEPS
            and ev.robot_spec["action_names"] == [a["name"] for a in c["axes"]],
            "fixture",
        )
        env = environment(store, scene, xml, spec)
        pin = store.prepare(release, c, env, world="simulation", run=name)
        with TemporaryDirectory() as tmp, roboharness_probe.client_for(Path(tmp), ev) as client:
            binding = roboharness.JointPosition(client, c, approved_spec=spec)

            def sense(now):
                if scene["fault"] == "silence" and now == 4 * TICK:
                    return None
                return binding.sense(now)

            run = Run(
                store,
                pin,
                parts | env,
                task="move",
                goal="settle",
                generation=1,
                deadline_ns=(STEPS + 3) * TICK,
                lower=[a["min"] for a in c["axes"]],
                upper=[a["max"] for a in c["axes"]],
                sense=sense,
                decide=decide,
                apply=binding.apply,
                barrier=binding.barrier,
                audit=log.append,
            )
            for i in range(STEPS):
                run.step(i, TICK / 1e9)
                if run.requests:
                    break
                require(ev._steps == i + 1, "step_mismatch")
                # Only the referee sees unrounded simulator position and velocity.
                samples.append(
                    [[float(x * 1e6) for x in v] for v in (ev.data.qpos, ev.data.qvel)]
                )
            require(run.dispatched == run.receipts == ev._steps == len(samples), "lost_step")
            require(binding.done == (run.dispatched == STEPS), "unexpected_end")
    finally:
        ev.close()
    grade = judge.grade(samples, goal)
    # An ask consumes a control tick without advancing this action-driven simulator.
    result = run.complete(
        run.dispatched,
        Assessment(
            run.dispatched * TICK, True, grade["target"], grade["constraints"], grade["history"]
        ),
        paused_on_ask=bool(run.requests),
    )
    row = dict(
        run=name,
        release=release,
        pin=pin,
        sdk=sdk,
        scene=scene,
        result=result,
        asks=run.requests,
        commands=run.dispatched,
        receipts=run.receipts,
        grade=grade,
    )
    evidence = store.put(canonical(dict(row=row, log=log, truth=samples)))
    return row | {"evidence": evidence}


def observations(store, row):
    """Whitelist inputs. Exclude tracker, hidden scenario, future labels and session data."""
    log = parse(store.read(row["evidence"]))["log"]
    return dict(
        run=row["run"],
        goal_um=row["scene"]["goal"],
        observations=[
            dict(t_ns=e["sampled_ns"], q_um=e["values"]) for e in log if e["op"] == "observe"
        ],
        writes=[
            dict(t_ns=e["now"], command_um=e["values"]) for e in log if e["op"] == "commit"
        ],
        requests=row["asks"],
    )
