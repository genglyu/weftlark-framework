"""Optional RoboHarness Dex v1 adapter for an exclusive, synchronous simulator.

The application supplies an already bound client and an independently reviewed
specification. It owns the evaluator, exclusivity, clock and any exit proof.
No connection discovery or access to a user's active workspace occurs here.
"""

from decimal import Decimal

from ..lock import canonical, contract, require
from .native import Reading

SCALE = 1_000_000
UNITS = {"um", "urad"}
CONTROLLERS = {
    "JOINT_POSITION",
    "JOINT_POSITION_WITH_BASE_POSE",
    "BIMANUAL_JOINT_POSITION_WITH_BASE_POSE",
}


def number(x):
    require(type(x) in (int, float), "invalid_number")
    v = Decimal(str(x))
    require(v.is_finite(), "invalid_number")
    return v


def micro(x):
    value = number(x) * SCALE
    require(-(2**31) <= value < 2**31 and value == int(value), "unrepresentable_input")
    return int(value)


def validate(config, spec):
    """The profile supplies units, bounds, approved increments and channel order."""
    contract(config)
    require(
        config["mode"] == "position"
        and spec.get("benchmark") == "roboharness_dex_v1"
        and spec.get("controller") in CONTROLLERS,
        "unsupported_controller",
    )
    require(all(c["unit"] in UNITS for c in config["inputs"] + config["axes"]), "unknown_unit")
    axes = config["axes"]
    require(
        type(spec.get("action_dim")) is int
        and spec["action_dim"] == len(axes)
        and spec.get("action_names") == [a["name"] for a in axes],
        "wrong_axes",
    )
    for field in ("action_low", "action_high"):
        require(
            isinstance(spec.get(field), list) and len(spec[field]) == len(axes),
            "missing_bounds",
        )
    for a, lo, hi in zip(axes, spec["action_low"], spec["action_high"], strict=True):
        require(
            number(lo) * SCALE <= a["min"] < a["max"] <= number(hi) * SCALE, "outside_limits"
        )
    require(
        all(
            type(spec.get(k)) is int and spec[k] > 0
            for k in ("max_steps", "control_freq_hz", "substeps")
        ),
        "invalid_timing",
    )
    tick = int(config["tick_ns"])
    require(
        tick * spec["control_freq_hz"] == 10**9
        and number(spec.get("timestep_s")) * 10**9 * spec["substeps"] == tick,
        "clock_mismatch",
    )


class JointPosition:
    """One simulator step for each committed complete vector. No implicit retries.

    Use sense, apply and barrier with sim.native.Run. An interrupted action-only
    fixture is left paused. A controller needing free-running observations
    requires a different evaluator contract.
    """

    def __init__(self, client, config, *, approved_spec):
        spec = client.get_robot_spec()
        require(isinstance(spec, dict) and canonical(spec) == approved_spec, "wrong_spec")
        validate(config, spec)
        self._client = client
        self._inputs = tuple(i["name"] for i in config["inputs"])
        cameras = spec.get("cameras", [])
        require(
            isinstance(cameras, list)
            and all(isinstance(s, str) and s for s in cameras)
            and len(set(cameras)) == len(cameras),
            "invalid_cameras",
        )
        self._cameras = tuple(cameras)
        self._bounds = tuple((a["min"], a["max"]) for a in config["axes"])
        self._ctrl = tuple(a["initial"] for a in config["axes"])
        self._period = int(config["tick_ns"])
        self._limit = spec["max_steps"]
        self._index = 0
        self._sampled = False
        self._done = False
        self._stopped = False

    @property
    def done(self):
        """No more evaluator steps. This is not an outcome or an exit proof."""
        return self._done

    def _read(self, obs, index, expected):
        require(
            isinstance(obs, dict)
            and type(obs.get("step_index")) is int
            and obs["step_index"] == index
            and type(obs.get("max_steps")) is int
            and obs["max_steps"] == self._limit
            and type(obs.get("done")) is bool
            and index <= self._limit,
            "wrong_observation",
        )
        values = obs.get("proprio")
        require(
            isinstance(values, dict)
            and isinstance(values.get("ctrl"), list)
            and tuple(map(micro, values["ctrl"])) == expected,
            "wrong_receipt",
        )
        positions = values.get("joint_pos")
        require(
            isinstance(positions, dict) and all(k in positions for k in self._inputs),
            "missing_joint",
        )
        return tuple(micro(positions[k]) for k in self._inputs)

    def sense(self, now):
        reading, _ = self._sense(now, None)
        return reading

    def sense_rgb(self, now, camera):
        """One joint sample and one RGB array from the same SDK observation.

        The returned RGB array belongs to the caller. Calibration, depth,
        workspace paths and any other camera are excluded from this view.
        """
        require(isinstance(camera, str) and camera in self._cameras, "unknown_camera")
        return self._sense(now, camera)

    def _sense(self, now, camera):
        require(not self._stopped and not self._sampled and not self._done, "inactive_step")
        require(now == self._period * self._index, "wrong_clock")
        capture = camera is not None
        obs = self._client.get_obs(capture=capture, load_arrays=capture)
        q = self._read(obs, self._index, self._ctrl)
        require(not obs["done"] and self._index < self._limit, "episode_over")
        rgb = None
        if capture:
            frames = obs.get("cameras")
            require(
                isinstance(frames, dict) and isinstance(frames.get(camera), dict),
                "missing_camera",
            )
            rgb = frames[camera].get("rgb")
            shape = getattr(rgb, "shape", ())
            require(
                isinstance(shape, tuple)
                and len(shape) == 3
                and all(type(x) is int and x > 0 for x in shape)
                and shape[2] == 3
                and frames[camera].get("resolution") == list(shape[:2])
                and str(getattr(rgb, "dtype", "")) == "uint8",
                "invalid_image",
            )
        self._sampled = True
        return Reading(q, now), rgb

    def apply(self, values, seq):
        require(
            self._sampled and not self._done and not self._stopped and seq == self._index + 1,
            "wrong_step",
        )
        require(len(values) == len(self._bounds), "wrong_axes")
        # Dex v1 reports control values rounded to five decimal places.
        require(
            all(
                type(x) is int and lo <= x <= hi and x % 10 == 0
                for x, (lo, hi) in zip(values, self._bounds, strict=True)
            ),
            "unrepresentable_target",
        )
        self._sampled = False
        self._stopped = True
        obs, done = self._client.step(
            [v / SCALE for v in values], capture=False, load_arrays=False
        )
        self._read(obs, seq, tuple(values))
        require(type(done) is bool and obs["done"] == done, "inconsistent_completion")
        self._index = seq
        self._ctrl = tuple(values)
        self._done = done or seq == self._limit
        self._stopped = False
        return True

    def barrier(self, reason):
        self._stopped = True
