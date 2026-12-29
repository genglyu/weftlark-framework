"""Run a synthetic joint fixture with the public Dex evaluator and RobotClient.

Use a trusted, offline RoboHarness checkout. This test creates and owns a
temporary simulator workspace. It never opens an existing episode.
"""

import argparse
import json
import secrets
import socketserver
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from weftlark.lock import Archive, canonical, parse, require
from weftlark.sim import native, roboharness
from weftlark.sim.native import Action, Assessment, Run

TICK = 50_000_000
WIDTHS = {"SharpaWave": (28,), "ShadowHand": (26, 52)}


def fixture(width):
    """Synthetic independent slide and hinge axes, no hand or benchmark assets."""
    bodies = []
    motors = []
    channels = []
    axes = []
    for i in range(width):
        prefix = "L_" if width == 52 and i >= 26 else "R_"
        kind, unit = ("slide", "um") if i % 7 == 0 else ("hinge", "urad")
        j = f"{prefix}sensor{i}"
        a = f"{prefix}servo{i}"
        bodies.append(
            f'<body name="{prefix}stage{i}" pos="{i * 0.05} 0 0">'
            f'<joint name="{j}" type="{kind}" axis="1 0 0" damping="0.1" armature="0.01"/>'
            '<geom type="box" size="0.01 0.01 0.01" mass="0.1" contype="0" conaffinity="0"/></body>'
        )
        motors.append(f'<position name="{a}" joint="{j}" kp="12" ctrlrange="-0.1 0.1"/>')
        axes.append(dict(name=a, unit=unit, min=-90000, max=90000, max_step=2000, initial=0))
        if i in (0, width // 2, width - 1):
            channels.append(dict(name=j, unit=unit))
    xml = (
        '<mujoco><option timestep="0.002" gravity="0 0 0"/><worldbody>'
        + "".join(bodies)
        + "</worldbody><actuator>"
        + "".join(motors)
        + "</actuator></mujoco>"
    )
    config = dict(
        v="0.2",
        op="configure",
        resource="bench",
        profile="joint.v1",
        mode="position",
        clock="episode",
        epoch=1,
        floor=0,
        frame="bench",
        skill="ramp",
        revision="1",
        criterion="unknown.v1",
        context="calibration.1",
        tick_ns=str(TICK),
        ttl_ns=str(TICK * 3),
        inputs=channels,
        axes=axes,
    )
    return xml, config


def evaluator(xml, width):
    import mujoco
    from sim.base import DexEpisodeEvaluator, DexTask

    class Fixture(DexTask):
        robot_id = "weftlark_lab"
        robot_prefixes = ("R_", "L_") if width == 52 else ("R_",)
        hand_family = "synthetic"
        camera_names = ()
        primary_camera = ""
        control_freq_hz = 20
        max_steps = 4
        substeps = 25

        def build_spec(self):
            return mujoco.MjSpec.from_string(xml)

        def init_sim(self, model, data):
            mujoco.mj_forward(model, data)
            return {}

        def update_tracker(self, model, data, tracker):
            pass

        def check_success(self, model, data, tracker):
            # No task-level success criterion on this integration fixture.
            return False, {}

    return DexEpisodeEvaluator(Fixture(), img_w=64, img_h=48)


@contextmanager
def client_for(workspace, ev, *, camera_thread=None):
    """Local three-method test service for a newly created isolated evaluator."""
    from robot_sdk import RobotClient
    from sim.base import write_perception_snapshot

    folder = workspace / ".runtime"
    folder.mkdir()
    socket_path = str(folder / "test.sock")
    session = dict(
        episode_id="fixture", session_token=secrets.token_hex(16), socket_path=socket_path
    )
    (folder / "session.json").write_bytes(canonical(session))

    class Service(socketserver.StreamRequestHandler):
        def handle(self):
            # A generated handler class can survive until cyclic GC. Keep
            # ownership of the large evaluator on this one server instead.
            ev = self.server.evaluator
            msg = parse(self.rfile.readline())
            require(
                msg["episode_id"] == session["episode_id"]
                and msg["token"] == session["session_token"],
                "wrong_fixture",
            )
            method, params = msg["method"], msg["params"]
            if method == "get_robot_spec":
                result = dict(robot_spec=ev.robot_spec)
            else:
                capture = params["capture"]
                require(
                    type(capture) is bool and (not capture or camera_thread is not None),
                    "unexpected_camera",
                )
                if method == "step":
                    obs, done = ev._agent_step(params["action"], capture=capture)
                elif method == "observe":
                    obs, done = ev.get_agent_obs(capture=capture), False
                else:
                    raise ValueError("unsupported_method")
                manifest = write_perception_snapshot(
                    obs, workspace, done=done, write_cameras=capture
                )
                result = dict(obs=manifest, done=done)
            self.wfile.write(canonical(dict(ok=True, result=result)))

    with socketserver.UnixStreamServer(socket_path, Service) as server:
        server.evaluator = ev
        worker = camera_thread or ThreadPoolExecutor(max_workers=1)
        serving = worker.submit(server.serve_forever, poll_interval=0.02)
        try:
            with RobotClient(workspace_dir=workspace, timeout_sec=5) as client:
                yield client
        finally:
            server.shutdown()
            serving.result()
            del server.evaluator
            if camera_thread is None:
                worker.shutdown()


@contextmanager
def camera_client(workspace, factory):
    """Keep MuJoCo renderer creation, capture and teardown on one EGL thread."""
    with ThreadPoolExecutor(max_workers=1) as worker:
        ev = worker.submit(factory).result()
        try:
            with client_for(workspace, ev, camera_thread=worker) as client:
                yield ev, client
        finally:
            worker.submit(ev.close).result()


def probe(source, body, width, work):
    import _weftlark
    import mujoco
    from robot_sdk import RobotClient
    from sim.base import DexEpisodeEvaluator

    xml, c = fixture(width)
    ev = evaluator(xml, width)
    try:
        store = Archive(work / "objects")
        code = Path(__file__).read_bytes()
        spec = canonical(ev.robot_spec)
        # Review the local fixture separately from the SDK response.
        require(
            ev.robot_spec["action_names"] == [a["name"] for a in c["axes"]], "wrong_fixture"
        )
        require(ev.robot_spec["max_steps"] == 4, "unexpected_budget")
        release_parts = dict(
            skill=code,
            monitor=code,
            verifier=code,
            planner=None,
            model=None,
            memory=None,
            arbiter=None,
        )
        lib = source / "harness" / body / "robot_config" / "robot_sdk"
        base = source / "eval/dex/sim"
        require(
            Path(sys.modules[RobotClient.__module__].__file__).resolve() == lib / "client.py"
            and Path(sys.modules[DexEpisodeEvaluator.__module__].__file__).resolve()
            == base / "base.py",
            "unexpected_sdk",
        )
        env = dict(
            runtime=Path(_weftlark.__file__).read_bytes(),
            adapter=Path(roboharness.__file__).read_bytes(),
            transport=canonical(
                dict(
                    sdk=store.put((lib / "client.py").read_bytes()),
                    gate=store.put(Path(native.__file__).read_bytes()),
                )
            ),
            plant=canonical(
                dict(
                    xml=store.put(xml.encode()),
                    mujoco=mujoco.__version__,
                    evaluator=store.put((base / "base.py").read_bytes()),
                )
            ),
            calibration=spec,
            scenario=canonical(dict(width=width, fixture="synthetic")),
        )
        release = store.publish(c, release_parts)
        pin = store.prepare(release, c, env, world="simulation", run=f"{body}.{width}")
        log = []
        with client_for(work, ev) as client:
            adapter = roboharness.JointPosition(client, c, approved_spec=spec)

            def decide(now, reading):
                require(len(reading.values) == 3, "wrong_measurement")
                return Action(
                    tuple((now // TICK + 1) * (i + 1) * 10 for i in range(width)),
                    now + TICK * 2,
                )

            run = Run(
                store,
                pin,
                release_parts | env,
                task="exercise",
                generation=1,
                goal="step",
                deadline_ns=10 * TICK,
                lower=[-90000] * width,
                upper=[90000] * width,
                sense=adapter.sense,
                decide=decide,
                apply=adapter.apply,
                barrier=adapter.barrier,
                audit=log.append,
            )
            for i in range(4):
                run.step(i, TICK / 1e9)
            require(
                adapter.done and run.receipts == 4 and run.dispatched == 4, "incomplete_run"
            )
            require(run.status[2] == "unknown", "done_is_not_success")
        # The only service is now shut down and no integration is in flight.
    finally:
        ev.close()
    outcome = run.complete(4, Assessment(4 * TICK, True, "unknown", "unknown", "unknown"))
    require(outcome == "unknown", "no_independent_assessment")
    measurements = [e["values"] for e in log if e["op"] == "observe"]
    require(any(measurements[-1]), "no_motion")
    return dict(
        sdk=body,
        inputs=len(c["inputs"]),
        outputs=width,
        commits=run.dispatched,
        receipts=run.receipts,
        outcome=outcome,
        done=adapter.done,
        final_pre_step=measurements[-1],
        mujoco=mujoco.__version__,
    )


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("source", type=Path, help="trusted local RoboHarness checkout")
    args.add_argument("body", choices=WIDTHS)
    ns = args.parse_args()
    src = ns.source.resolve(strict=True)
    sys.path[:0] = [str(src / "eval/dex"), str(src / "harness" / ns.body / "robot_config")]
    for width in WIDTHS[ns.body]:
        with TemporaryDirectory() as work:
            print(json.dumps(probe(src, ns.body, width, Path(work))))


if __name__ == "__main__":
    main()
