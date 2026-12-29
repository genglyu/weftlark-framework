"""Value types for a single resource in a local monotonic clock domain."""

from dataclasses import dataclass
from typing import Protocol

Vector = tuple[float, ...]


@dataclass(frozen=True)
class Axis:
    name: str
    unit: str
    minimum: float
    maximum: float
    max_step: float  # Maximum setpoint change per local tick.
    max_correction: float  # Local cap on the S1 correction allowance.


@dataclass(frozen=True)
class Profile:
    resource: str
    axes: tuple[Axis, ...]
    tick_ns: int
    freshness_ns: tuple[tuple[str, int], ...]  # Required stream, local lifetime.


@dataclass(frozen=True)
class Order:
    """External task source. Resource assignment belongs to S3."""

    task_id: str
    goal: str
    deadline_ns: int


@dataclass(frozen=True)
class Mission:
    """S3 selects a goal, a resource and a deadline."""

    task_id: str
    resource: str
    goal: str
    deadline_ns: int


@dataclass(frozen=True)
class Skill:
    """S2 selects a skill and binds it to one resource generation."""

    mission: Mission
    name: str
    generation: int
    deadline_ns: int

    def request(self) -> "SkillRequest":
        """Expose only the fields needed to generate local motion."""
        return SkillRequest(self.mission.resource, self.name, self.generation, self.deadline_ns)


@dataclass(frozen=True)
class SkillRequest:
    """The S2 to S1 boundary carries no mission, axis targets or observations."""

    resource: str
    name: str
    generation: int
    deadline_ns: int


@dataclass(frozen=True)
class Reference:
    """S1 specifies an axis target and the authorized deviation on either side."""

    resource: str
    generation: int
    sequence: int
    starts_ns: int
    expires_ns: int
    target: Vector
    lower: Vector  # Relative to target. Nonpositive.
    upper: Vector  # Relative to target. Nonnegative.


@dataclass(frozen=True)
class Sample:
    resource: str
    generation: int
    stream: str
    sampled_ns: int
    arrived_ns: int
    values: Vector


@dataclass(frozen=True)
class Frame:
    """Read-only S0 input assembled from the active reference and local feedback."""

    reference: Reference
    samples: tuple[Sample, ...]
    previous: Vector
    now_ns: int


class LocalPolicy(Protocol):
    def __call__(self, frame: Frame) -> Vector:
        """Return one normalized correction in [-1, 1] per axis."""
        ...


@dataclass(frozen=True)
class Candidate:
    """A simulated setpoint. Physical execution requires separate evidence."""

    task_id: str
    resource: str
    generation: int
    sequence: int
    starts_ns: int
    ends_ns: int
    values: Vector
    limited: tuple[bool, ...]
