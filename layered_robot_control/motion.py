"""L5.1 / S1 example: synthesize a short reference from a skill and a sample."""

from .contracts import Profile, Reference, Sample, SkillRequest


def reference(
    profile: Profile, request: SkillRequest, sample: Sample, now_ns: int, sequence: int
) -> Reference:
    if request.resource != profile.resource or sample.resource != profile.resource:
        raise ValueError("wrong_resource")
    if sample.generation != request.generation:
        raise ValueError("wrong_generation")
    lifetime = dict(profile.freshness_ns).get(sample.stream)
    if lifetime is None or not (
        0 <= sample.sampled_ns <= sample.arrived_ns <= now_ns < sample.sampled_ns + lifetime
    ):
        raise ValueError("unavailable_observation")
    if now_ns >= request.deadline_ns:
        raise ValueError("expired_skill")

    goal = {
        ("hand", "flex"): (0.12, 0.08),
        ("base", "arc"): (0.25, -0.2),
    }.get((request.resource, request.name))
    if goal is None:
        raise ValueError("unsupported_skill")
    radius = tuple(a.max_correction for a in profile.axes)
    target = tuple(
        q + min(a.max_step, max(-a.max_step, g - q))
        for q, g, a in zip(sample.values, goal, profile.axes, strict=True)
    )
    return Reference(
        profile.resource,
        request.generation,
        sequence,
        now_ns,
        min(now_ns + 5 * profile.tick_ns, request.deadline_ns),
        target,
        tuple(-r for r in radius),
        radius,
    )
