"""Separate, simulated sensing, acceptance and external scoring at the control sample rate."""

from dataclasses import dataclass
from math import isfinite

from .mechanics import TICK_NS, State

STATION_UM = 160_000
POSITION_LIMIT = 1_500
SPEED_LIMIT = 4_000
LAG_LIMIT = 12_000
PEAK_LIMIT = 220_000
DWELL = 11  # Endpoints included, 100 ms at 100 Hz.
POSITION_ERROR = 75  # micrometres, including quantization and calibration
SPEED_ERROR = 60  # micrometres per second
ENCODER_ERROR = 20


def quantized(value, quantum):
    if not isfinite(value):
        raise ArithmeticError("non-finite instrument input")
    return round(value * 1e6 / quantum) * quantum


@dataclass(frozen=True)
class Reading:
    encoder: int
    station: int | None
    tool_rate: int
    load_rate: int

    @property
    def still(self):
        return max(abs(self.tool_rate), abs(self.load_rate)) + SPEED_ERROR <= SPEED_LIMIT


@dataclass(frozen=True)
class Sensors:
    """Model an encoder, a station gauge and two independent velocity pickups."""

    encoder_bias: int
    station_bias: int
    camera: bool = True

    def __post_init__(self):
        if abs(self.encoder_bias) > 10 or abs(self.station_bias) > 50:
            raise ValueError("calibration outside declared uncertainty")

    def sample(self, state: State):
        return Reading(
            quantized(state.tool, 20) + self.encoder_bias,
            quantized(state.load, 50) + self.station_bias if self.camera else None,
            quantized(state.tool_speed, 100),
            quantized(state.load_speed, 100),
        )


def grade(distance, error, limit):
    if distance is None:
        return "unknown"
    if distance + error <= limit:
        return "pass"
    return "fail" if distance - error > limit else "unknown"


def combine(*values):
    if "fail" in values:
        return "fail"
    return "unknown" if "unknown" in values else "pass"


class Verifier:
    """Only recorded instruments and applied references may justify a task verdict."""

    def __init__(self):
        self.steady = 0
        self.peak = self.lag = 0
        self.history = "pass"
        self.last_ns = 0

    def update(self, now_ns, sample, setpoint):
        if now_ns <= self.last_ns:
            raise ValueError("duplicate or regressing measurement")
        if now_ns != self.last_ns + TICK_NS:
            self.steady = 0
            self.history = combine(self.history, "unknown")
        self.last_ns = now_ns
        self.peak = max(self.peak, abs(sample.load_rate))
        self.lag = max(self.lag, abs(setpoint - sample.encoder))
        self.history = combine(
            self.history,
            grade(self.peak, SPEED_ERROR, PEAK_LIMIT),
            grade(self.lag, ENCODER_ERROR, LAG_LIMIT),
        )
        self.steady = self.steady + 1 if sample.still else 0

    @property
    def exited(self):
        return self.steady >= DWELL

    def findings(self, sample):
        error = None if sample.station is None else abs(sample.station - STATION_UM)
        return dict(
            target=grade(error, POSITION_ERROR, POSITION_LIMIT),
            constraints="pass" if self.exited else "unknown",
            history=self.history,
        )


def oracle(path):
    """External read-only score. Called after the episode closes, never by the controller."""
    final = path[-1]
    pos = abs(final["load"] * 1e6 - STATION_UM) <= POSITION_LIMIT
    stopped = len(path) >= DWELL and all(
        max(abs(p["tool_speed"]), abs(p["load_speed"])) * 1e6 <= SPEED_LIMIT
        for p in path[-DWELL:]
    )
    history = all(
        abs(p["load_speed"]) * 1e6 <= PEAK_LIMIT
        and abs(p["command"] - p["tool"] * 1e6) <= LAG_LIMIT
        for p in path
    )
    return dict(
        position=pos, stopped=stopped, history=history, passed=pos and stopped and history
    )
