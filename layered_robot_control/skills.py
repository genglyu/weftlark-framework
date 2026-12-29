"""L5.2 / S2 example: choose a skill without access to axis targets."""

from .contracts import Mission, Skill


def select_skill(mission: Mission, generation: int) -> Skill:
    name = {
        ("hand", "shape"): "flex",
        ("base", "turn"): "arc",
    }.get((mission.resource, mission.goal))
    if name is None:
        raise ValueError("unsupported_mission")
    return Skill(mission, name, generation, mission.deadline_ns)
