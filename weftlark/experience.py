"""Immutable offline records for a single skill, generation and observation stream."""

from collections import Counter
from dataclasses import asdict, dataclass

from .contracts import Candidate, Reference, Sample, Skill


@dataclass(frozen=True)
class Decision:
    """What was observed, requested and proposed at a given time."""

    tick: int
    now_ns: int
    observation: Sample
    reference: Reference
    candidate: Candidate | None = None
    rejection: str | None = None

    def __post_init__(self) -> None:
        if (self.candidate is None) == (self.rejection is None):
            raise ValueError("Expected exactly one candidate or rejection")
        if self.rejection is not None and not self.rejection.strip():
            raise ValueError("Missing rejection reason")
        obs, ref = self.observation, self.reference
        if (obs.resource, obs.generation) != (ref.resource, ref.generation):
            raise ValueError("Observation belongs to another resource or generation")
        if not 0 <= obs.sampled_ns <= obs.arrived_ns <= self.now_ns:
            raise ValueError("Observation unavailable at decision time")
        if self.candidate is not None:
            c = self.candidate
            if (c.resource, c.generation, c.sequence, c.starts_ns) != (
                ref.resource,
                ref.generation,
                ref.sequence,
                self.now_ns,
            ):
                raise ValueError("Candidate does not match the decision")

    def trace_row(self) -> dict:
        """Compact display format. Use the full record for offline analysis."""
        row = {
            "tick": self.tick,
            "now_ns": self.now_ns,
            "resource": self.observation.resource,
            "sample_ns": self.observation.sampled_ns,
            "observed": self.observation.values,
        }
        if self.candidate is None:
            return {**row, "status": "rejected", "reason": self.rejection}
        return {**row, "status": "candidate", "candidate": asdict(self.candidate)}


@dataclass(frozen=True)
class Episode:
    """A chronological decision history. Physical task outcome remains unobserved."""

    skill: Skill
    decisions: tuple[Decision, ...]

    def __post_init__(self) -> None:
        if not self.decisions or not isinstance(self.decisions, tuple):
            raise ValueError("Expected a nonempty tuple of decisions")
        mission = self.skill.mission
        stream = self.decisions[0].observation.stream
        last_tick = last_time = -1
        seen: dict[int, Sample] = {}
        for d in self.decisions:
            if d.tick <= last_tick or d.now_ns <= last_time:
                raise ValueError("Decisions must be strictly ordered")
            last_tick, last_time = d.tick, d.now_ns
            obs = d.observation
            if (obs.resource, obs.generation, obs.stream) != (
                mission.resource,
                self.skill.generation,
                stream,
            ):
                raise ValueError("Mixed resources, generations or streams")
            if d.candidate is not None and d.candidate.task_id != mission.task_id:
                raise ValueError("Candidate belongs to another task")
            if seen.setdefault(obs.sampled_ns, obs) != obs:
                raise ValueError("Conflicting observation at the same sample time")

    def summary(self) -> dict:
        reasons = Counter(d.rejection for d in self.decisions if d.rejection is not None)
        return {
            "task_id": self.skill.mission.task_id,
            "skill": self.skill.name,
            "ticks": len(self.decisions),
            "distinct_observations": len({d.observation.sampled_ns for d in self.decisions}),
            "candidates": sum(d.candidate is not None for d in self.decisions),
            "rejections": dict(reasons),
            "task_outcome": "unknown",
        }
