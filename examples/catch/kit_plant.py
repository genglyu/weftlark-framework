"""Small USD scene for the synchronous Kit extension. Loaded only in Kit."""

import omni.kit.app
import omni.physics.core
import omni.physx
import weftlark_kit
from pxr import Gf, PhysxSchema, Usd, UsdGeom, UsdPhysics, UsdUtils

from .bench import PERIOD


def body(shape, position, kinematic):
    op = shape.AddTranslateOp()
    op.Set(Gf.Vec3d(*position))
    prim = shape.GetPrim()
    api = UsdPhysics.RigidBodyAPI.Apply(prim)
    api.CreateKinematicEnabledAttr(kinematic)
    UsdPhysics.MassAPI.Apply(prim).CreateMassAttr(0.04)
    UsdPhysics.CollisionAPI.Apply(prim)
    collision = PhysxSchema.PhysxCollisionAPI.Apply(prim)
    collision.CreateContactOffsetAttr(0.0005)
    collision.CreateRestOffsetAttr(0.0)
    return op, api


class Plant:
    name = "kit"

    def __init__(self, scene):
        self.hook = weftlark_kit.extension()
        manager = omni.kit.app.get_app().get_extension_manager()
        self.version = manager.get_enabled_extension_id("omni.physics.physx")
        self.sim = omni.physics.core.get_physics_simulation_interface()
        registry = omni.physics.core.get_physics_interface()
        self.backend = next(
            i
            for i in registry.get_simulation_ids()
            if "physx" in registry.get_simulation_name(i).lower()
        )
        self.query = omni.physx.get_physx_scene_query_interface()
        stage = self.stage = Usd.Stage.CreateInMemory()
        UsdGeom.SetStageMetersPerUnit(stage, 1.0)
        UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
        scene_api = UsdPhysics.Scene.Define(stage, "/Scene")
        scene_api.CreateGravityDirectionAttr(Gf.Vec3f(0, 0, -1))
        scene_api.CreateGravityMagnitudeAttr(9.81)
        api = PhysxSchema.PhysxSceneAPI.Apply(scene_api.GetPrim())
        api.CreateEnableGPUDynamicsAttr(False)
        api.CreateBroadphaseTypeAttr("MBP")
        api.CreateTimeStepsPerSecondAttr(500)
        sphere = UsdGeom.Sphere.Define(stage, "/Ball")
        sphere.CreateRadiusAttr(0.020)
        sphere.CreateDisplayColorAttr([(1, 1, 1)])
        self.ball, self.rigid = body(
            sphere, (scene.x_mm / 1000, 0.0, scene.height_mm / 1000), False
        )
        self.motion = []
        for i, x in enumerate((-0.072, 0.072)):
            for j, z in enumerate((0.045, 0.150)):
                cube = UsdGeom.Cube.Define(stage, f"/Jaw{i}_{j}")
                cube.CreateSizeAttr(1.0)
                cube.CreateDisplayColorAttr([(0.5, 0.5, 0.5)])
                op, _ = body(cube, (x, 0.0, z), True)
                cube.AddScaleOp().Set(Gf.Vec3f(0.056, 0.070, 0.008))
                self.motion.append((op, i, z))
        self.description = stage.GetRootLayer().ExportToString().encode()
        self.cache = UsdUtils.StageCache.Get()

    def ray(self, x, height):
        hit = self.query.raycast_closest((x, -0.2, height), (0, 1, 0), 0.4)
        path = hit.get("collision")
        if not path:
            return False
        shape = UsdGeom.Gprim.Get(self.stage, path)
        return min(shape.GetDisplayColorAttr().Get()[0]) >= 0.8

    def range_m(self):
        hit = self.query.raycast_closest((0, 0, 0.120), (0, 0, -1), 0.2)
        return hit["distance"] if hit.get("hit") else 0.0

    def ledge_positions_um(self):
        # Probe each outside face at y=25 mm, beyond the sphere's radius.
        positions = []
        for side in (-1, 1):
            for height in (0.045, 0.150):
                hit = self.query.raycast_closest(
                    (side * 0.2, 0.025, height), (-side, 0, 0), 0.2
                )
                if not hit.get("hit"):
                    return None
                positions.append(round(side * (0.2 - hit["distance"] - 0.028) * 1e6))
        return positions

    def apply(self, values, seq):
        for op, i, z in self.motion:
            if not op.Set(Gf.Vec3d(values[i] * 1e-6, 0.0, z)):
                return False
        return True

    def disturb(self):
        self.rigid.GetVelocityAttr().Set(Gf.Vec3f(2.0, 0.0, 0.0))

    def truth(self):
        return list(self.ball.Get())

    def attach(self, run):
        self.handle = self.cache.Insert(self.stage)
        sid = self.handle.ToLongInt()
        try:
            if not self.sim.initialize(sid):
                raise RuntimeError("initialization failed")
            self.hook.attach(run, stage_id=sid, simulation_id=self.backend.id)
        except Exception:
            if self.sim.get_attached_stage() == sid:
                self.sim.close()
            self.cache.Erase(self.handle)
            raise

    def advance(self, index):
        self.sim.simulate(PERIOD, index * PERIOD)
        self.sim.fetch_results()
        self.hook.check(index + 1)

    def detach(self):
        self.hook.detach()
        self.sim.close()
        self.cache.Erase(self.handle)
