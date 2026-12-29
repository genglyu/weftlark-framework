"""Kinematic ledges and roof pieces surrounding a free 40 g sphere."""

import mujoco as mj
import numpy as np

from weftlark.sim.native import MuJoCo

XML = """<mujoco model="catch">
  <option timestep="0.002" gravity="0 0 -9.81" integrator="Euler"/>
  <default><geom friction="0.45" solref="0.005 1" solimp="0.98 0.99 0.001"/></default>
  <worldbody>
    <body name="ball" pos="0 0 {z}">
      <freejoint/>
      <geom name="white" type="sphere" size="0.020" mass="0.04" rgba="1 1 1 1"/>
    </body>
    <body name="left" mocap="true" pos="-0.072 0 0">
      <geom type="box" pos="0 0 0.045" size="0.028 0.035 0.004"/>
      <geom type="box" pos="0 0 0.150" size="0.028 0.035 0.004"/>
    </body>
    <body name="right" mocap="true" pos="0.072 0 0">
      <geom type="box" pos="0 0 0.045" size="0.028 0.035 0.004"/>
      <geom type="box" pos="0 0 0.150" size="0.028 0.035 0.004"/>
    </body>
  </worldbody>
</mujoco>"""


class Plant:
    name = "mujoco"
    version = mj.__version__

    def __init__(self, scene):
        self.description = XML.format(z=scene.height_mm / 1000).encode()
        self.model = mj.MjModel.from_xml_string(self.description.decode())
        self.data = mj.MjData(self.model)
        self.data.qpos[0] = scene.x_mm / 1000
        mj.mj_forward(self.model, self.data)
        self.hit = np.empty(1, dtype=np.int32)
        self.direction = np.array([0.0, 1.0, 0.0])

    def ray(self, x, height):
        distance = mj.mj_ray(
            self.model,
            self.data,
            np.array([x, -0.2, height]),
            self.direction,
            None,
            1,
            -1,
            self.hit,
        )
        # Any sufficiently light surface trips the ray, regardless of identity.
        return bool(0 <= distance <= 0.4 and min(self.model.geom_rgba[self.hit[0], :3]) >= 0.8)

    def range_m(self):
        distance = mj.mj_ray(
            self.model,
            self.data,
            np.array([0.0, 0.0, 0.120]),
            np.array([0.0, 0.0, -1.0]),
            None,
            1,
            -1,
            self.hit,
        )
        return distance if distance > 0 else 0.0

    def ledge_positions_um(self):
        positions = []
        for side in (-1, 1):
            for height in (0.045, 0.150):
                distance = mj.mj_ray(
                    self.model,
                    self.data,
                    np.array([side * 0.2, 0.025, height]),
                    np.array([-side, 0.0, 0.0]),
                    None,
                    1,
                    -1,
                    self.hit,
                )
                if not 0 <= distance <= 0.2:
                    return None
                positions.append(round(side * (0.2 - distance - 0.028) * 1e6))
        return positions

    def apply(self, values, seq):
        self.data.mocap_pos[:, 0] = np.array(values) * 1e-6
        return True

    def disturb(self):
        self.data.qvel[0] = 2.0

    def truth(self):
        return self.data.qpos[:3].tolist()

    def attach(self, run):
        self.engine = MuJoCo(self.model, self.data, run)

    def advance(self, index):
        self.engine.step()
        # Update only the spatial transforms needed for the next ray.
        mj.mj_fwdPosition(self.model, self.data)

    def detach(self):
        self.engine.run.cancel("detached")
