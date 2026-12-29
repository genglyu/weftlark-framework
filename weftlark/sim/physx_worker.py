"""Isolated Kit worker. Run inside the local Isaac Sim image through transport.PhysX."""

import json
import os
import sys
from pathlib import Path

from mechanics import SIDE, TOOL_MASS, Fixture, State, forces


class Rail:
    def __init__(self):
        import omni.physx
        from pxr import UsdUtils

        self.cache = UsdUtils.StageCache.Get()
        self.sim = omni.physx.get_physx_simulation_interface()
        self.handle = None

    def close(self):
        if self.handle is not None:
            self.sim.detach_stage()
            self.cache.Erase(self.handle)
            self.handle = None

    def reset(self, fixture):
        import carb
        from pxr import Gf, PhysicsSchemaTools, PhysxSchema, Usd, UsdGeom, UsdPhysics

        self.close()
        self.fixture = fixture
        self.vec = carb.Float3
        self.stage = stage = Usd.Stage.CreateInMemory()
        UsdGeom.SetStageMetersPerUnit(stage, 1.0)
        UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
        UsdPhysics.SetStageKilogramsPerUnit(stage, 1.0)
        scene = UsdPhysics.Scene.Define(stage, "/Scene")
        scene.CreateGravityDirectionAttr(Gf.Vec3f(0, 0, -1))
        scene.CreateGravityMagnitudeAttr(9.81)
        px = PhysxSchema.PhysxSceneAPI.Apply(scene.GetPrim())
        px.CreateEnableGPUDynamicsAttr(False)
        px.CreateBroadphaseTypeAttr("MBP")
        px.CreateTimeStepsPerSecondAttr(1_000_000_000 // fixture.dt_ns)
        self.bodies = []
        for name, x, y, mass in [
            ("Tool", 0, 0, TOOL_MASS),
            ("Load", SIDE + fixture.gap, fixture.lateral, fixture.mass),
        ]:
            path = "/" + name
            cube = UsdGeom.Cube.Define(stage, path)
            cube.CreateSizeAttr(SIDE)
            pos = cube.AddTranslateOp()
            pos.Set(Gf.Vec3d(x, y, 0))
            prim = cube.GetPrim()
            rigid = UsdPhysics.RigidBodyAPI.Apply(prim)
            UsdPhysics.MassAPI.Apply(prim).CreateMassAttr(mass)
            body = PhysxSchema.PhysxRigidBodyAPI.Apply(prim)
            body.CreateSleepThresholdAttr(0)
            body.CreateLinearDampingAttr(0)
            UsdPhysics.CollisionAPI.Apply(prim)
            collision = PhysxSchema.PhysxCollisionAPI.Apply(prim)
            collision.CreateContactOffsetAttr(0.0002)
            collision.CreateRestOffsetAttr(0.0)
            guide = UsdPhysics.PrismaticJoint.Define(stage, path + "Guide")
            guide.CreateAxisAttr("X")
            guide.CreateBody1Rel().SetTargets([path])
            guide.CreateLocalPos0Attr(Gf.Vec3f(0, y, 0))
            guide.CreateLowerLimitAttr(-0.2)
            guide.CreateUpperLimitAttr(0.5)
            self.bodies.append(
                (PhysicsSchemaTools.sdfPathToInt(path), pos, rigid.GetVelocityAttr(), y)
            )

        self.handle = self.cache.Insert(stage)
        self.stage_id = self.handle.ToLongInt()
        if not self.sim.attach_stage(self.stage_id):
            raise RuntimeError("PhysX could not attach rail")
        # Bind the scene at rest before setting the origin of the control clock.
        self.sim.simulate(fixture.dt, 0.0)
        self.sim.fetch_results()
        self.step = 1
        self.state = self._read()
        return self.state

    def _read(self):
        a, b = self.bodies
        return State(a[1].Get()[0], b[1].Get()[0], a[2].Get()[0], b[2].Get()[0]).checked()

    def reset_cart(self, step_ms, initial):
        """Separate one-body fixture for the controller transition study."""
        import carb
        from pxr import Gf, PhysicsSchemaTools, PhysxSchema, Usd, UsdGeom, UsdPhysics

        self.close()
        self.vec = carb.Float3
        self.dt = step_ms / 1000
        self.count = 10 // step_ms
        self.stage = stage = Usd.Stage.CreateInMemory()
        UsdGeom.SetStageMetersPerUnit(stage, 1.0)
        UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
        UsdPhysics.SetStageKilogramsPerUnit(stage, 1.0)
        scene = UsdPhysics.Scene.Define(stage, "/Scene")
        scene.CreateGravityMagnitudeAttr(0.0)
        px = PhysxSchema.PhysxSceneAPI.Apply(scene.GetPrim())
        px.CreateEnableGPUDynamicsAttr(False)
        px.CreateBroadphaseTypeAttr("MBP")
        px.CreateTimeStepsPerSecondAttr(1000 // step_ms)
        cube = UsdGeom.Cube.Define(stage, "/Cart")
        cube.CreateSizeAttr(0.02)
        self.pos = cube.AddTranslateOp()
        self.pos.Set(Gf.Vec3d(initial[0] / 1000, 0, 0))
        prim = cube.GetPrim()
        self.velocity = UsdPhysics.RigidBodyAPI.Apply(prim).CreateVelocityAttr()
        UsdPhysics.MassAPI.Apply(prim).CreateMassAttr(1.0)
        body = PhysxSchema.PhysxRigidBodyAPI.Apply(prim)
        body.CreateSleepThresholdAttr(0)
        body.CreateLinearDampingAttr(0)
        guide = UsdPhysics.PrismaticJoint.Define(stage, "/Guide")
        guide.CreateAxisAttr("X")
        guide.CreateBody1Rel().SetTargets(["/Cart"])
        self.cart = PhysicsSchemaTools.sdfPathToInt("/Cart")
        self.handle = self.cache.Insert(stage)
        self.stage_id = self.handle.ToLongInt()
        if not self.sim.attach_stage(self.stage_id):
            raise RuntimeError("PhysX could not attach cart")
        self.sim.simulate(self.dt, 0.0)
        self.sim.fetch_results()
        self.step = 1
        self.velocity.Set(Gf.Vec3f(initial[1] / 1000, 0, 0))
        return self.cart_state()

    def cart_state(self):
        return [1000 * self.pos.Get()[0], 1000 * self.velocity.Get()[0]]

    def cart_tick(self, force_mn):
        states = []
        for _ in range(self.count):
            self.sim.apply_force_at_pos(
                self.stage_id,
                self.cart,
                self.vec(force_mn / 1000, 0, 0),
                self.vec(self.pos.Get()[0], 0, 0),
            )
            self.sim.simulate(self.dt, self.step * self.dt)
            self.sim.fetch_results()
            self.step += 1
            states.append(self.cart_state())
        return states

    def advance(self, target_um):
        for _ in range(self.fixture.steps):
            applied = forces(target_um, self.state, self.fixture.drag)
            for i, (path, _, _, y) in enumerate(self.bodies):
                self.sim.apply_force_at_pos(
                    self.stage_id,
                    path,
                    self.vec(applied[i], 0, 0),
                    self.vec(self.state[i], y, 0),
                )
            self.sim.simulate(self.fixture.dt, self.step * self.fixture.dt)
            self.sim.fetch_results()
            self.step += 1
            self.state = self._read()
        return self.state


def reply(value):
    print("WF-RAIL " + json.dumps(value, allow_nan=False), flush=True)


def serve():
    bench = Rail()
    try:
        reply({"version": Path("/isaac-sim/VERSION").read_text().strip()})
        for line in sys.stdin:
            req = json.loads(line)
            if "reset" in req:
                state = bench.reset(Fixture(**req["reset"]))
            elif "cart" in req:
                state = bench.reset_cart(**req["cart"])
            elif "force_mn" in req:
                reply({"id": req["id"], "states": bench.cart_tick(req["force_mn"])})
                continue
            elif "advance" in req:
                state = bench.advance(req["advance"])
            elif "predict" in req:
                path = [bench.advance(value) for value in req["predict"]]
                reply({"id": req["id"], "states": path})
                continue
            else:
                raise ValueError("invalid operation")
            reply({"id": req["id"], "state": state})
    finally:
        bench.close()


if __name__ == "__main__":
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
            "--enable",
            "omni.physx",
            "--/app/extensions/registryEnabled=false",
            "--/app/enableStdoutOutput=false",
            "--/plugins/carb.tasking.plugin/threadCount=3",
        ]
    )
    try:
        app.update()
        serve()
    finally:
        app.shutdown()
