"""A synthetic planar two-link arm for visual corrections. No device I/O."""

import math
import random

PERIOD = 250_000_000
LIMIT = 12
INITIAL = (-450, 1150)  # milliradians
BOUNDS = ((-1800, 1700), (100, 2500))
INCREMENT = 350
CAMERA = "overhead"
SDK = "SharpaWave"
XML = """
<mujoco>
  <compiler angle="radian"/>
  <option timestep="0.002" gravity="0 0 0"/>
  <visual>
    <global offwidth="512" offheight="480"/>
    <headlight ambient=".62 .62 .62" diffuse=".45 .45 .45" specular="0 0 0"/>
  </visual>
  <default>
    <geom contype="0" conaffinity="0" mass="0.008"/>
    <joint type="hinge" axis="0 0 1" armature=".018" damping=".05"/>
  </default>
  <worldbody>
    <camera name="overhead" pos="0 0 1.15" fovy="52"/>
    <geom type="plane" size="1 1 .01" rgba=".09 .14 .20 1"/>
    <body name="goal" mocap="true">
      <geom type="cylinder" size=".035 .001" rgba="0 .92 1 1"/>
      <geom type="cylinder" pos="0 0 .002" size=".025 .001" rgba=".09 .14 .20 1"/>
    </body>
    <body name="R_shoulder" pos="0 0 .02">
      <joint name="R_q0"/>
      <geom type="capsule" fromto="0 0 0 .24 0 0" size=".012"
            rgba=".85 .87 .90 1" mass=".090"/>
      <geom type="cylinder" pos="0 0 .017" size=".021 .003" rgba="1 .69 .02 1"/>
      <body name="R_forearm" pos=".24 0 0">
        <joint name="R_q1"/>
        <geom type="capsule" fromto="0 0 0 .19 0 0" size=".010"
              rgba=".85 .87 .90 1" mass=".075"/>
        <geom type="cylinder" pos="0 0 .017" size=".017 .003" rgba=".15 .96 .22 1"/>
        <geom type="cylinder" pos=".19 0 .017" size=".013 .003" rgba="1 .04 .42 1"/>
        <site name="R_tip_center" pos=".19 0 0" size=".001" rgba="0 0 0 0"/>
      </body>
    </body>
  </worldbody>
  <actuator>
    <position name="R_A0" joint="R_q0" kp="35" kv="1.7" ctrlrange="-1.8 1.7"/>
    <position name="R_A1" joint="R_q1" kp="35" kv="1.7" ctrlrange=".1 2.5"/>
  </actuator>
</mujoco>
"""


def configure(initial=INITIAL):
    return dict(
        v="0.2",
        op="configure",
        resource="arm",
        profile="joint.v1",
        mode="position",
        clock="episode",
        epoch=1,
        floor=0,
        frame="bench",
        skill="visual",
        revision="1",
        criterion="alignment.1",
        context="overhead.1",
        tick_ns=str(PERIOD),
        ttl_ns=str(PERIOD * 3),
        inputs=[dict(name=f"R_q{i}", unit="urad") for i in range(2)],
        axes=[
            dict(
                name=f"R_A{i}",
                unit="urad",
                min=lo * 1000,
                max=hi * 1000,
                max_step=INCREMENT * 1000,
                initial=q * 1000,
            )
            for i, (q, (lo, hi)) in enumerate(zip(initial, BOUNDS, strict=True))
        ],
    )


def targets(seed):
    generator = random.Random(seed)

    def point(theta, elbow):
        return [
            0.24 * math.cos(theta) + 0.19 * math.cos(theta + elbow),
            0.24 * math.sin(theta) + 0.19 * math.sin(theta + elbow),
            0.036,
        ]

    return [
        point(generator.uniform(0.30, 0.95), generator.uniform(0.75, 1.65)),
        point(generator.uniform(-1.50, -0.65), generator.uniform(0.95, 1.90)),
    ]


def model(condition):
    if condition == "normal":
        return XML
    if condition == "reversed":
        # The initial pose is identical. The physical shoulder angle is -0.9 - q0.
        return XML.replace(
            '<joint name="R_q0"/>', '<joint name="R_q0" axis="0 0 -1" ref="-.9"/>'
        )
    if condition == "stalled":
        return XML.replace('joint="R_q0" kp="35"', 'joint="R_q0" kp="0"')
    if condition == "unmarked":
        return XML.replace('rgba="0 .92 1 1"', 'rgba=".09 .14 .20 1"')
    raise ValueError("unknown_fixture")


def fixture(condition, seed=None):
    """Change viewpoint and start pose without revealing the shoulder sign."""
    xml = model(condition)
    if seed is None:
        return INITIAL, xml
    rng = random.Random(seed)
    initial = rng.randint(-570, -280), rng.randint(800, 1560)
    yaw = rng.uniform(-math.pi, math.pi)
    height = rng.uniform(1.08, 1.25)
    xml = xml.replace('pos="0 0 1.15"', f'pos="0 0 {height}" euler="0 0 {yaw}"')
    # Both mechanisms start in the same pose and at the same setpoint.
    xml = xml.replace('ref="-.9"', f'ref="{2 * initial[0] / 1000}"')
    return initial, xml


def evaluator(first, xml, initial=INITIAL):
    import mujoco
    from sim.base import DexEpisodeEvaluator, DexTask

    class Alignment(DexTask):
        robot_id = "weftlark_arm"
        robot_prefixes = ("R_",)
        hand_family = "synthetic"
        camera_names = (CAMERA,)
        primary_camera = CAMERA
        control_freq_hz = 4
        max_steps = LIMIT
        substeps = 125

        def build_spec(self):
            return mujoco.MjSpec.from_string(xml)

        def init_sim(self, model, data):
            data.qpos[:] = data.ctrl[:] = [q / 1000 for q in initial]
            data.mocap_pos[0] = first
            mujoco.mj_forward(model, data)
            return {}

        def check_success(self, model, data, tracker):
            return False, {}

    return DexEpisodeEvaluator(Alignment(), img_w=512, img_h=480)


def measure(ev):
    import mujoco

    mujoco.mj_forward(ev.model, ev.data)
    tip = ev.data.site("R_tip_center").xpos[:2]
    return dict(
        error_mm=math.dist(tip, ev.data.mocap_pos[0, :2]) * 1000,
        speed_rad_s=float(max(abs(ev.data.qvel))),
    )


def score(history, *, completed, moved):
    tail = history[-2:]
    if not completed or len(history) < (4 if moved else 2):
        return "unknown"
    return (
        "pass"
        if all(s["error_mm"] <= 9.0 and s["speed_rad_s"] <= 0.04 for s in tail)
        else "fail"
    )
