"""Local contract for a one-kilogram slider. Units are mm, mm/s, mN and 10 ms ticks.

The model is a sampled double integrator with piecewise constant force. Bounds
include sensor and command quantization. External forces, lag and lost actuation
are outside this model. The physical test uses MuJoCo separately.
"""

from itertools import pairwise
from math import ceil

DT = 0.01
GOAL = 18.0
GAIN = 16
BRAKE = 18
RAMP = 10
TRANSFER = 36
RECOVERY = 50
DWELL = 5
LIMIT = 132
DEADLINE = 150
ENTRY = (3.5, 40.0)
CAPTURE = (3.0, 40.0)
RECOVERABLE = (30.0, 190.0)
REST = (1.0, 10.0)
ALLOWED = (40.0, 400.0)
MAX_FORCE = 20000
ROUND = 0.0005
# Assumed residual on any prefix of a control tick after the declared
# integrator rule. Check this assumption against every recorded substep.
DX, DV = 0.00025, 0.002


def within(state, box, target=0.0, margin=0.0):
    x, v = state
    return abs(x - target) + margin <= box[0] and abs(v) + margin <= box[1]


def target(step):
    return GOAL * min(1.0, (step + 1) / RAMP)


def feedback(state, ref=0.0, gain=GAIN):
    x, v = state
    u = round(gain**2 * (ref - x) - 2 * gain * v)
    if abs(u) > MAX_FORCE:
        raise ValueError("force outside this model")
    return u


def segment(state, u, semi_ms=0):
    x, v = state
    return x + v * DT + 0.5 * DT * (DT + semi_ms / 1000) * u, v + DT * u


def maintain(state):
    """Test one A interval, reserving recovery even at an intermediate stop."""
    x, v = state
    _, end_v = segment(state, feedback(state))
    speed = max(abs(v), abs(end_v)) + ROUND + DV
    return within((abs(x) + speed * DT + ROUND + DX, speed), RECOVERABLE)


def envelope(initial, gain, steps, reference, semi_ms):
    """Bounds at sample times from a centered box plus past independent errors.

    The generator directions retain x/v correlation across steps. Replacing
    the set by an axis-aligned box after each step would compound wrapping.
    """
    x = v = 0.0
    generators = [(initial[0], 0.0), (0.0, initial[1])]
    noise = (gain**2 + 2 * gain) * ROUND + 0.5
    for k in range(steps + 1):
        dx = sum(abs(a) for a, _ in generators) + 1e-8
        dv = sum(abs(b) for _, b in generators) + 1e-8
        u = gain**2 * (reference(k) - x) - 2 * gain * v
        peak = abs(u) + sum(abs(gain**2 * a + 2 * gain * b) for a, b in generators) + noise
        yield x, v, dx, dv, peak
        x, v = segment((x, v), u, semi_ms)
        generators = [
            segment((a, b), -(gain**2) * a - 2 * gain * b, semi_ms) for a, b in generators
        ]
        generators.extend((segment((0, 0), noise, semi_ms), (DX, 0), (0, DV)))


def bounds(initial, gain, steps, reference, destination, final, dwell, region, semi_ms=0):
    records = list(envelope(initial, gain, steps, reference, semi_ms))
    peaks = []
    for here, later in pairwise(records):
        x, v, dx, dv, u = here
        speed = max(abs(v) + dv, abs(later[1]) + later[3]) + DV
        # Speed is affine before numerical residuals. Bound the whole interval.
        distance = abs(x) + dx + DT * speed + DX
        if not within((distance, speed), region) or u > MAX_FORCE:
            raise ValueError(("path not covered", here, later))
        peaks.append((distance, speed, u))
    tail = []
    for (x, v, dx, dv, _), later in pairwise(records[-dwell - 1 :]):
        speed = max(abs(v) + dv, abs(later[1]) + later[3]) + DV
        tail.append((abs(x - final) + dx + speed * DT + DX + 2 * ROUND, speed + 2 * ROUND))
    if not all(within(s, destination) for s in tail):
        raise ValueError(("end condition not covered", tail))

    def maxima(rows):
        return [ceil(max(a) * 1e6) / 1e6 for a in zip(*rows, strict=True)]

    return dict(interval_max=maxima(peaks), tail_max=maxima(tail))


def review_model(semi_ms=0):
    """One offline check for the fixed model, before opening an execution."""
    return dict(
        transfer=bounds(ENTRY, GAIN, TRANSFER, target, CAPTURE, GOAL, 1, RECOVERABLE, semi_ms),
        recovery=bounds(
            RECOVERABLE, BRAKE, RECOVERY, lambda _: 0.0, REST, 0.0, DWELL, ALLOWED, semi_ms
        ),
    )
