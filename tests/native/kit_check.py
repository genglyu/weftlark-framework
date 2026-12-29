"""Inside the licensed headless Kit image. Launch with tools/check_kit.sh."""

import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent


def smoke(extension, sim):
    """Exercise the real simulation step, pause and stop hooks on an empty stage."""
    import _weftlark
    import omni.physics.core
    import omni.timeline
    from pxr import PhysxSchema, Usd, UsdPhysics, UsdUtils

    from weftlark.lock import BEHAVIOR, ENVIRONMENT, OPTIONAL, Archive
    from weftlark.sim.native import Action, Reading, Run

    registry = omni.physics.core.get_physics_interface()
    backend = next(
        i
        for i in registry.get_simulation_ids()
        if "physx" in registry.get_simulation_name(i).lower()
    )
    timeline = omni.timeline.get_timeline_interface()
    for operation in ("pause", "stop", "detach", "dt", "scene"):
        stage = Usd.Stage.CreateInMemory()
        scene = UsdPhysics.Scene.Define(stage, "/Scene")
        api = PhysxSchema.PhysxSceneAPI.Apply(scene.GetPrim())
        api.CreateEnableGPUDynamicsAttr(False)
        api.CreateTimeStepsPerSecondAttr(500)
        cache = UsdUtils.StageCache.Get()
        handle = cache.Insert(stage)
        stage_id = handle.ToLongInt()
        sim.initialize(stage_id)
        try:
            writes = []
            barriers = []
            with TemporaryDirectory() as root:
                archive = Archive(root)
                behavior = {k: None if k in OPTIONAL else k.encode() for k in BEHAVIOR}
                environment = {k: k.encode() for k in ENVIRONMENT}
                environment["runtime"] = Path(_weftlark.__file__).read_bytes()
                config = dict(
                    v="0.2",
                    op="configure",
                    resource="hook",
                    profile="smoke",
                    clock="physics",
                    epoch=1,
                    floor=0,
                    tick_ns="2000000",
                    ttl_ns="5000000",
                    frame="stage",
                    context="kit",
                    skill="echo",
                    revision="1",
                    mode="test",
                    criterion="none",
                    inputs=[],
                    axes=[dict(name="echo", unit="count", min=0, max=4, initial=0, max_step=1)],
                )
                release = archive.publish(config, behavior)
                pin = archive.prepare(
                    release, config, environment, world="simulation", run=operation
                )
                run = Run(
                    archive,
                    pin,
                    behavior | environment,
                    task="smoke",
                    goal="test",
                    generation=1,
                    deadline_ns=100_000_000,
                    lower=[0],
                    upper=[4],
                    sense=lambda now: Reading((), now),
                    decide=lambda now, _: Action((1,), now + 4_000_000),
                    apply=lambda values, seq, out=writes: out.append(seq) is None,
                    barrier=barriers.append,
                )
                extension.attach(
                    run,
                    stage_id=stage_id,
                    simulation_id=backend.id,
                    scene_path=1 if operation == "scene" else 0,
                )
                dt = 0.001 if operation == "dt" else 0.002
                sim.simulate(dt, 0.0)
                sim.fetch_results()
                if operation in ("dt", "scene"):
                    try:
                        extension.check(1)
                    except RuntimeError:
                        pass
                    assert not writes and run.fault == (
                        "wrong_period" if operation == "dt" else "missing_callback"
                    ), (writes, run.fault)
                else:
                    extension.check(1)
                    if operation == "detach":
                        extension.detach()
                    else:
                        timeline.play()
                        timeline.commit()
                        getattr(timeline, operation)()
                        timeline.commit()
                    sim.simulate(dt, dt)
                    sim.fetch_results()
                    assert writes == [1] and run.fault == (
                        "detached" if operation == "detach" else "timeline_" + operation
                    ), (writes, run.fault)
                assert run.status == ("retiring", "vetoed", "unknown") and barriers == [
                    run.fault
                ]
                print(
                    "WEFTLARK",
                    json.dumps(dict(probe=operation, writes=len(writes), fault=run.fault)),
                    flush=True,
                )
        finally:
            extension.detach()
            sim.close()
            cache.Erase(handle)
    return backend


def main():
    kit = os.environ["CARB_APP_PATH"]
    sys.path.insert(0, kit)
    from kit_app import KitApp

    app = KitApp()
    app.startup(
        [
            kit + "/apps/omni.app.empty.kit",
            "--no-window",
            "--ext-folder",
            "/isaac-sim/extscache",
            "--ext-folder",
            "/isaac-sim/exts",
            "--ext-folder",
            str(ROOT / "exts"),
            "--enable",
            "omni.physics.physx",
            "--enable",
            "weftlark.sim",
            "--/app/extensions/registryEnabled=false",
            "--/app/enableStdoutOutput=false",
            "--/plugins/carb.tasking.plugin/threadCount=3",
        ]
    )
    try:
        app.update()
        import omni.physics.core
        import weftlark_kit

        sim = omni.physics.core.get_physics_simulation_interface()
        extension = weftlark_kit.extension()
        smoke(extension, sim)
        if "--catch" in sys.argv:
            sys.path.insert(0, str(ROOT))
            from examples.catch.kit_plant import Plant
            from examples.catch.transfer import compare
            from weftlark.lock import Archive

            with TemporaryDirectory() as temp:
                compare(Plant, Archive(temp), ROOT / "candidate.json")
        print(
            "WEFTLARK", json.dumps(dict(done=True, python=sys.version.split()[0])), flush=True
        )
    except Exception:
        import traceback

        print(traceback.format_exc(), file=sys.__stderr__, flush=True)
        raise
    finally:
        app.shutdown()


if __name__ == "__main__":
    main()
