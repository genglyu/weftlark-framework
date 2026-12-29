"""Receiver's independent, privileged simulation score. No policy calls."""

from .policy import STEPS, TOLERANCE, TRAVEL, WINDOW

SPEED = 4000  # micrometres per second


def grade(samples, goal):
    """Only the 20 Hz sample instants are covered, not continuous travel."""
    tail = samples[STEPS - WINDOW :]
    error = max(
        (abs(x - g) for q, _ in tail for x, g in zip(q, goal, strict=True)), default=None
    )
    speed = max((abs(v) for _, dq in tail for v in dq), default=None)
    peak = max((abs(x) for q, _ in samples for x in q), default=0)
    coverage = "pass" if len(samples) == STEPS else "unknown"
    target = coverage
    if tail and (error > TOLERANCE or speed > SPEED):
        target = "fail"
    return dict(
        target=target,
        constraints="fail" if peak > TRAVEL else coverage,
        history=coverage,
        error_um=error,
        speed_um_s=speed,
        peak_um=peak,
    )
