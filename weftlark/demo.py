"""Two small synthetic examples with deliberately late inputs."""

from collections.abc import Iterator

from .contracts import Axis, LocalPolicy, Order, Profile, Sample
from .control import Rejected, Session
from .control.feedback import feedback
from .control.motion import reference
from .experience import Decision, Episode
from .planning import assign, select_skill

MS = 1_000_000

HAND = Profile(
    "hand",
    (Axis("finger_a", "rad", 0, 1, 0.02, 0.01), Axis("finger_b", "rad", 0, 1, 0.02, 0.01)),
    2 * MS,
    (("encoder", 8 * MS),),
)
BASE = Profile(
    "base",
    (Axis("forward", "m/s", -1, 1, 0.05, 0.02), Axis("yaw_rate", "rad/s", -1, 1, 0.04, 0.01)),
    20 * MS,
    (("odometry", 80 * MS),),
)


def episode(resource: str, *, policy: LocalPolicy = feedback) -> Episode:
    """Exercise the layer boundaries with a synthetic first-order response."""
    profile, goal = {"hand": (HAND, "shape"), "base": (BASE, "turn")}[resource]
    tick = profile.tick_ns
    order = Order(f"{resource}-example", goal, 12 * tick)
    mission = assign(order, frozenset({profile.resource}))
    skill = select_skill(mission, generation=1)
    request = skill.request()
    measured = (0.0, 0.0)
    session = Session(profile, skill, measured, policy)
    decisions = []
    for i in range(9):
        now = i * tick
        # Repeat the last sample on ticks 1–3. At tick 3 its lifetime
        # ends exactly at the proposed end time, so the check must fail.
        if i not in (1, 2, 3):
            sample = Sample(
                resource, skill.generation, profile.freshness_ns[0][0], now, now, measured
            )
        if i in (0, 4):  # Deliberately miss the third update at tick 8.
            ref = reference(profile, request, sample, now, i // 4)
            session.submit(ref, now)
        try:
            candidate = session.step(now, (sample,))
        except Rejected as exc:
            decisions.append(Decision(i, now, sample, ref, rejection=str(exc)))
            continue
        decisions.append(Decision(i, now, sample, ref, candidate=candidate))
        measured = tuple(
            q + 0.5 * (u - q) for q, u in zip(measured, candidate.values, strict=True)
        )

    return Episode(skill, tuple(decisions))


def trace(resource: str, *, policy: LocalPolicy = feedback) -> Iterator[dict]:
    """Render the compact trace of a short offline episode."""
    for decision in episode(resource, policy=policy).decisions:
        yield decision.trace_row()
