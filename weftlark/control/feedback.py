"""Compute a correction without task or skill information."""

from ..contracts import Frame, Vector


def feedback(frame: Frame) -> Vector:
    """Propose a proportional, dimensionless correction."""
    ref = frame.reference
    return tuple(
        min(1.0, max(-1.0, (target - value) / scale)) if scale else 0.0
        for target, value, scale in zip(
            ref.target, frame.samples[0].values, ref.upper, strict=True
        )
    )
