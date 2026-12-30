"""Offline composition of nested task results, distinct from a resource's write gate.

One trusted, serialized observer per simulated reservation domain and clock.
Inputs are decoded by the caller. Names identify sources, not credentials.
This module issues no grants or commands. A release only retires a simulation claim.
"""

from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass
from types import MappingProxyType

from .lock import canonical, digest, require


def joint_result(observed: str, required: Iterable[str]) -> str:
    """Fold all required verdicts, including the independent joint observation.

    The caller supplies a complete manifest. Use 'unknown' for a missing result,
    never drop the corresponding member. A leaf has no children.
    """
    grades = {observed, *required}
    require(grades <= {"pass", "fail", "unknown"}, "wrong_result")
    if "fail" in grades:
        return "fail"
    return "unknown" if "unknown" in grades else "pass"


@dataclass(frozen=True)
class Part:
    """An independent goal. Leaves name one physical lane; groups need their own result."""

    name: str
    subject: str
    selection: str
    criterion: str
    assessor: str
    lane: str = ""
    children: tuple["Part", ...] = ()


@dataclass(frozen=True)
class Mission:
    """A finite tree for *this* composition. The same subject may have several roles."""

    run: str
    task: str
    clock: str
    generation: int
    map_version: str
    policy: str
    start: int
    deadline: int
    owner: str
    root: Part
    shared: tuple[str, ...]

    @property
    def pin(self) -> str:
        return digest(canonical(dict(world="simulation", mission=asdict(self))))


@dataclass(frozen=True)
class Finding:
    pin: str
    part: str
    by: str
    sampled: int
    received: int
    result: str


@dataclass(frozen=True)
class Survey:
    """Account for every lane and shared object after the last ordinary request."""

    pin: str
    by: str
    sampled: int
    received: int
    retired: frozenset[str]
    cleared: frozenset[str]
    stopped: bool


def _names(*items):
    require(all(type(x) is str and x.strip() for x in items), "missing_identity")


def _time(value):
    require(type(value) is int and 0 <= value < 2**63, "invalid_time")
    return value


def _tree(mission):
    _names(
        mission.run,
        mission.task,
        mission.clock,
        mission.map_version,
        mission.policy,
        mission.owner,
        *mission.shared,
    )
    require(_time(mission.generation) > 0, "invalid_generation")
    require(_time(mission.start) < _time(mission.deadline), "invalid_interval")
    require(
        type(mission.shared) is tuple and len(set(mission.shared)) == len(mission.shared),
        "duplicate_resource",
    )
    resources = set(mission.shared)
    lanes = set()
    parts = {}
    pending = [mission.root]
    while pending:
        part = pending.pop()
        _names(part.name, part.subject, part.selection, part.criterion, part.assessor)
        require(part.name not in parts, "repeated_part")
        require(
            type(part.children) is tuple
            and type(part.lane) is str
            and bool(part.children) != bool(part.lane),
            "invalid_part",
        )
        require(part.assessor != part.subject, "self_assessment")
        parts[part.name] = part
        if part.lane:
            _names(part.lane)
            require(part.lane not in resources, "duplicate_resource")
            resources.add(part.lane)
            lanes.add(part.lane)
        else:
            pending.extend(part.children)
    actors = {p.subject for p in parts.values()}
    require(mission.owner not in actors, "self_clearance")
    require(all(p.assessor not in actors for p in parts.values()), "self_assessment")
    return MappingProxyType(parts), frozenset(lanes), frozenset(resources)


class Reservation:
    """A running or retired simulation record. No automatic release on timeouts."""

    def __init__(self, mission, now):
        self.parts, self.lanes, self.resources = _tree(mission)
        self.mission = mission
        self.pin = mission.pin
        self.since = now
        self.retired = None
        self.cleared = None
        self._findings: dict[str, Finding] = {}
        self.findings = MappingProxyType(self._findings)
        self._contradictions = set()

    def outcome(self, part=None):
        """A parent's positive grade never replaces a missing child or vice versa."""
        node = self.mission.root if part is None else self.parts[part]
        evidence = self.findings.get(node.name)
        grade = evidence.result if evidence else "unknown"
        if node.name in self._contradictions:
            grade = "unknown"
        return joint_result(grade, (self.outcome(child.name) for child in node.children))


class Book:
    """Single-owner, in-memory test ledger. Calls must be serialized.

    The oracle checks the exact roster, every current selection, approvals,
    map, policy and live revocation state. A false or unknown answer retires
    the record, even if the prior configuration is later restored.
    """

    def __init__(self, owner: str, clock: str, current: Callable[[Mission], bool]):
        _names(owner, clock)
        self.owner = owner
        self.clock = clock
        self._current = current
        self._now = 0
        self._held: dict[str, str] = {}
        self._generation: dict[str, int] = {}
        self._active: dict[str, Reservation] = {}

    def owner_of(self, resource):
        return self._held.get(resource)

    def _advance(self, now):
        if _time(now) < self._now:
            for r in self._active.values():
                if r.retired is None:
                    r.retired = self._now
            require(False, "clock_rollback")
        self._now = now

    def reserve(self, mission: Mission, now: int) -> Reservation:
        self._advance(now)
        r = Reservation(mission, now)
        require(mission.owner == self.owner and mission.clock == self.clock, "wrong_domain")
        require(mission.start <= now < mission.deadline, "outside_interval")
        require(mission.generation > self._generation.get(mission.task, 0), "old_generation")
        require(all(v.mission.task != mission.task for v in self._active.values()), "task_held")
        require(not r.resources.intersection(self._held), "occupied")
        require(self._current(mission) is True, "not_qualified")
        self._generation[mission.task] = mission.generation
        self._active[r.pin] = r
        self._held.update(dict.fromkeys(r.resources, r.pin))
        return r

    def _check(self, r, now):
        self._advance(now)
        require(self._active.get(r.pin) is r, "wrong_reservation")

    def retire(self, r: Reservation, now: int):
        self._check(r, now)
        if r.retired is None:
            r.retired = now

    def current(self, r: Reservation, now: int) -> bool:
        """Extra veto only. Local observation, platform and write checks still apply."""
        self._check(r, now)
        if r.retired is not None:
            return False
        try:
            fresh = now < r.mission.deadline and self._current(r.mission) is True
        except Exception:
            self.retire(r, now)
            raise
        if not fresh:
            self.retire(r, now)
        return fresh

    def record(self, r: Reservation, f: Finding, now: int):
        require(self.current(r, now), "retired")
        require(f.pin == r.pin and f.part in r.parts, "wrong_scope")
        node = r.parts[f.part]
        require(f.by == node.assessor, "wrong_assessor")
        require(r.since <= _time(f.sampled) <= _time(f.received) <= now, "wrong_time")
        require(f.result in ("pass", "fail", "unknown"), "wrong_result")
        old = r.findings.get(f.part)
        if old is not None and old != f:
            r._contradictions.add(f.part)
            self.retire(r, now)
            raise ValueError("conflicting_final_grade")
        if f.result == "pass":
            for child in node.children:
                prior = r.findings.get(child.name)
                require(
                    prior is not None
                    and prior.received <= f.sampled
                    and r.outcome(child.name) == "pass",
                    "child_not_verified",
                )
        r._findings[f.part] = f
        if f.result != "pass":
            self.retire(r, now)

    def release(self, r: Reservation, proof: Survey, now: int):
        """A failed job can still be independently accounted for. It stays failed."""
        self._check(r, now)
        require(r.retired is not None, "not_retired")
        require(proof.pin == r.pin and proof.by == self.owner, "wrong_survey")
        require(r.retired < _time(proof.sampled) <= _time(proof.received) <= now, "wrong_time")
        require(
            proof.stopped is True and proof.retired == r.lanes and proof.cleared == r.resources,
            "incomplete_clearance",
        )
        for resource in r.resources:
            del self._held[resource]
        del self._active[r.pin]
        r.cleared = now
