"""Physical fixture and servo shared by two independently integrated rail models.

SI units internally. The application supplies a setpoint in micrometres. Only the plant
uses exact state for its internal servo and passive load. No task decisions live here.
"""

from dataclasses import dataclass
from functools import lru_cache
from math import isfinite
from typing import NamedTuple

TICK_NS = 10_000_000
SIDE = 0.040
TOOL_MASS = 0.45
STIFFNESS = 900.0
DAMPING = 35.0
FORCE_LIMIT = 7.0


@dataclass(frozen=True)
class Fixture:
    dt_ns: int = 1_000_000
    gap: float = 0.010
    mass: float = 0.35
    drag: float = 8.0
    lateral: float = 0.0

    def __post_init__(self):
        if self.dt_ns not in (500_000, 1_000_000, 2_000_000):
            raise ValueError("unsupported physics step")
        if not (
            0.001 <= self.gap <= 0.03
            and 0.1 <= self.mass <= 2
            and 0 <= self.drag <= 100
            and 0 <= self.lateral <= 0.2
        ):
            raise ValueError("fixture outside bench bounds")

    @property
    def steps(self):
        return TICK_NS // self.dt_ns

    @property
    def dt(self):
        return self.dt_ns * 1e-9


class State(NamedTuple):
    tool: float
    load: float
    tool_speed: float
    load_speed: float

    def checked(self):
        if not all(isfinite(x) for x in self):
            raise ArithmeticError("plant produced non-finite state")
        return self


def forces(target_um, state, drag):
    force = STIFFNESS * (target_um * 1e-6 - state.tool) - DAMPING * state.tool_speed
    return max(-FORCE_LIMIT, min(FORCE_LIMIT, force)), -drag * state.load_speed


@lru_cache(maxsize=32)
def _model(fixture):
    import mujoco

    return mujoco.MjModel.from_xml_string(f"""
    <mujoco model="weftlark_linear_transfer_1">
      <option timestep="{fixture.dt}" gravity="0 0 -9.81" integrator="Euler"/>
      <default>
        <joint type="slide" axis="1 0 0" range="-0.2 0.5" limited="true"/>
        <geom type="box" size="{SIDE / 2} {SIDE / 2} {SIDE / 2}" condim="1"
              solref="0.005 1" solimp="0.95 0.99 0.001"/>
      </default>
      <worldbody>
        <body name="tool"><joint/><geom mass="{TOOL_MASS}"/></body>
        <body name="load" pos="0 {fixture.lateral} 0"><joint/><geom mass="{fixture.mass}"/></body>
      </worldbody>
    </mujoco>
    """)


class MuJoCo:
    def __init__(self):
        import mujoco

        self.api = mujoco
        self.version = mujoco.__version__

    def reset(self, fixture):
        self.fixture = fixture
        self.model = _model(fixture)
        self.data = self.api.MjData(self.model)
        self.data.qpos[1] = SIDE + fixture.gap
        self.api.mj_forward(self.model, self.data)
        return self._read()

    def _read(self):
        d = self.data
        return State(float(d.qpos[0]), float(d.qpos[1]), float(d.qvel[0]), float(d.qvel[1]))

    def advance(self, target_um):
        state = self._read()
        for _ in range(self.fixture.steps):
            self.data.qfrc_applied[:] = forces(target_um, state, self.fixture.drag)
            self.api.mj_step(self.model, self.data)
            state = self._read()
        if self.data.warning.number.any():
            raise ArithmeticError("MuJoCo integration warning")
        return state.checked()
