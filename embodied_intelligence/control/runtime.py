"""Deterministic, single-writer reference interpreter for offline use."""

from sys import float_info

from ..contracts import Candidate, Frame, LocalPolicy, Profile, Reference, Sample, Skill, Vector


class Rejected(ValueError):
    """A failed check. The exception string is a stable reason code."""


def _require(ok: bool, reason: str) -> None:
    if not ok:
        raise Rejected(reason)


def _counter(n: int) -> bool:
    return type(n) is int and n >= 0


def _name(value: str) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _number(value: float) -> bool:
    return type(value) in (int, float) and abs(value) <= float_info.max


def _vector(values: Vector, size: int) -> None:
    _require(isinstance(values, tuple) and len(values) == size, "axis_count")
    _require(all(_number(value) for value in values), "nonfinite_value")


def _position(profile: Profile, values: Vector) -> None:
    _vector(values, len(profile.axes))
    for axis, value in zip(profile.axes, values, strict=True):
        _require(axis.minimum <= value <= axis.maximum, "position_limit")


def _validate(profile: Profile) -> None:
    _require(_name(profile.resource), "invalid_resource")
    _require(_counter(profile.tick_ns) and profile.tick_ns > 0, "invalid_tick")
    _require(isinstance(profile.axes, tuple) and bool(profile.axes), "missing_axes")
    _require(len({a.name for a in profile.axes}) == len(profile.axes), "duplicate_axis")
    for axis in profile.axes:
        _require(_name(axis.name) and _name(axis.unit), "axis_metadata")
        _vector((axis.minimum, axis.maximum, axis.max_step, axis.max_correction), 4)
        _require(
            axis.minimum < axis.maximum and axis.max_step > 0 and axis.max_correction >= 0,
            "invalid_axis",
        )
    streams = profile.freshness_ns
    _require(isinstance(streams, tuple) and bool(streams), "missing_streams")
    for name, ttl in streams:
        _require(_name(name) and _counter(ttl) and ttl > profile.tick_ns, "invalid_stream")
    _require(len(dict(streams)) == len(streams), "duplicate_stream")


class Session:
    """One skill generation. The caller supplies ordered events and a fixed policy.

    Construct a new session with a fresh generation on task or clock reset.
    A reference can serve several local ticks until its deadline.
    """

    def __init__(self, profile: Profile, skill: Skill, initial: Vector, policy: LocalPolicy):
        _validate(profile)
        _position(profile, initial)
        _require(profile.resource == skill.mission.resource, "wrong_resource")
        _require(
            _name(skill.name) and _name(skill.mission.goal) and _name(skill.mission.task_id),
            "invalid_skill",
        )
        _require(
            all(
                _counter(n)
                for n in (skill.generation, skill.deadline_ns, skill.mission.deadline_ns)
            ),
            "invalid_counter",
        )
        _require(0 < skill.deadline_ns <= skill.mission.deadline_ns, "skill_deadline")
        self._profile = profile
        # Keep timing and correlation metadata only. The policy receives a Frame.
        self._task_id = skill.mission.task_id
        self._generation = skill.generation
        self._deadline_ns = skill.deadline_ns
        self._policy = policy
        self._previous = initial
        self._reference: Reference | None = None
        self._last_event = 0
        self._next_tick = 0
        self._samples: dict[str, Sample] = {}

    def _clock(self, now_ns: int) -> None:
        _require(_counter(now_ns) and now_ns >= self._last_event, "clock_regression")
        self._last_event = now_ns

    def submit(self, ref: Reference, now_ns: int) -> None:
        """Install a fresh motion reference. Rejection leaves the prior reference intact."""
        self._clock(now_ns)
        _require(ref.resource == self._profile.resource, "wrong_resource")
        _require(
            all(
                _counter(n)
                for n in (ref.generation, ref.sequence, ref.starts_ns, ref.expires_ns)
            ),
            "invalid_counter",
        )
        _require(ref.generation == self._generation, "wrong_generation")
        _require(
            self._reference is None or ref.sequence > self._reference.sequence,
            "sequence_regression",
        )
        _require(
            ref.starts_ns <= now_ns < ref.expires_ns <= self._deadline_ns,
            "reference_window",
        )
        _position(self._profile, ref.target)
        _vector(ref.lower, len(ref.target))
        _vector(ref.upper, len(ref.target))
        for axis, lo, hi in zip(self._profile.axes, ref.lower, ref.upper, strict=True):
            _require(
                -axis.max_correction <= lo <= 0 <= hi <= axis.max_correction,
                "correction_authority",
            )
        self._reference = ref

    def step(self, now_ns: int, samples: tuple[Sample, ...]) -> Candidate:
        """Evaluate one tick. A rejected tick produces no candidate."""
        self._clock(now_ns)
        ref = self._reference
        if ref is None:
            raise Rejected("missing_reference")
        _require(now_ns >= self._next_tick, "overlapping_tick")
        end = now_ns + self._profile.tick_ns
        _require(end < ref.expires_ns, "expired_reference")
        required = dict(self._profile.freshness_ns)
        by_name = {s.stream: s for s in samples}
        _require(
            len(samples) == len(by_name) and by_name.keys() == required.keys(), "stream_set"
        )
        ordered = tuple(by_name[name] for name in required)
        for s in ordered:
            _require(s.resource == ref.resource, "wrong_resource")
            _require(
                _counter(s.generation) and s.generation == ref.generation, "wrong_generation"
            )
            _require(
                _counter(s.sampled_ns)
                and _counter(s.arrived_ns)
                and s.sampled_ns <= s.arrived_ns <= now_ns,
                "unavailable_sample",
            )
            last = self._samples.get(s.stream)
            if last is not None:
                _require(s.sampled_ns >= last.sampled_ns, "sample_regression")
                _require(s.sampled_ns != last.sampled_ns or s == last, "conflicting_sample")
            _require(end < s.sampled_ns + required[s.stream], "stale_sample")
            _vector(s.values, len(ref.target))

        frame = Frame(ref, ordered, self._previous, now_ns)
        action = self._policy(frame)
        _vector(action, len(ref.target))
        values, limited = [], []
        for axis, q, lo, hi, prev, a in zip(
            self._profile.axes,
            ref.target,
            ref.lower,
            ref.upper,
            self._previous,
            action,
            strict=True,
        ):
            _require(-1 <= a <= 1, "invalid_action")
            left = max(axis.minimum, q + lo, prev - axis.max_step)
            right = min(axis.maximum, q + hi, prev + axis.max_step)
            _require(left <= right, "infeasible_step")
            proposed = q + a * (hi if a >= 0 else -lo)
            _require(_number(proposed), "nonfinite_value")
            value = min(right, max(left, proposed))
            values.append(value)
            limited.append(value != proposed)

        self._previous = tuple(values)
        self._next_tick = end
        self._samples = by_name
        return Candidate(
            self._task_id,
            ref.resource,
            ref.generation,
            ref.sequence,
            now_ns,
            end,
            self._previous,
            tuple(limited),
        )
