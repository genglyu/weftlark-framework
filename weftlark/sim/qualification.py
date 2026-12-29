"""The skill forms and tests a local transition. No upper model can write its memory."""

from dataclasses import asdict

from .gate import BINDING, GOAL
from .mechanics import TICK_NS
from .skill import PROGRAMS, WARNING_UM, Feedback, Habit

PROFILE = {
    "format": "rail.habit.1",
    "world": "simulation",
    "skill": BINDING["skill"],
    "revision": BINDING["revision"],
    "profile": BINDING["profile"],
    "criterion": BINDING["criterion"],
    "context": BINDING["context"],
    "goal": GOAL,
    "period_ns": TICK_NS,
    "warning_um": WARNING_UM,
}


def infer(initial, frames, ask, resume):
    """Use two ticks of warning lead and three matching local steps after recovery."""
    if not 3 <= ask < resume <= len(frames) - 3 or not frames[ask - 1].concerning():
        raise ValueError("need an observed alert and recovery")
    precursor = frames[ask - 3]
    steps = {frames[k].setpoint - frames[k - 1].setpoint for k in range(resume, resume + 3)}
    matches = [name for name, step in PROGRAMS.items() if steps == {step}]
    if len(matches) != 1:
        raise ValueError("recovery does not identify a known local step")
    return Habit(initial, matches[0], precursor.setpoint - precursor.encoder)


def candidate(discovery):
    # Only the accepted local trace is projected into the learning rule. Do not use the
    # advisor's chosen name, fixture parameters, end station or external simulation score.
    if len(discovery["changes"]) != 1 or discovery["result"]["outcome"] != "success":
        raise ValueError("need a single successful recovery")
    change = discovery["changes"][0]
    return infer(
        discovery["setup"]["initial"]["name"],
        [Feedback(p["command"], p["readings"]["encoder"]) for p in discovery["path"]],
        change["ask_ns"] // TICK_NS,
        change["resume_ns"] // TICK_NS,
    )


def retain(discovery, checks):
    """Keep the local rule only after three separate, monitored, unguided checks."""
    if len(checks) != 3:
        raise ValueError("missing validation runs")
    habit = candidate(discovery)
    runs = [discovery, *checks]
    ids = [x["setup"]["run"] for x in runs]
    if len(set(ids)) != 4:
        raise ValueError("duplicate qualification history")
    for entry in runs:
        if (
            not entry["setup"]["monitor"]
            or entry["setup"]["fault"] != "none"
            or entry["result"]["phase"] != "closed"
            or entry["result"]["outcome"] != "success"
            or entry["result"]["cause"] != "finished"
            or entry["final_program"] != habit.program
        ):
            raise ValueError("incomplete or failed qualification")
    if any(
        x["requests"]
        or not x["activation"]
        or x["setup"]["habit"] != asdict(habit)
        or x["setup"]["initial"]["name"] != habit.initial
        for x in checks
    ):
        raise ValueError("validation did not demonstrate independent use")
    return PROFILE | dict(
        transition=asdict(habit), step_um=PROGRAMS[habit.program], qualified_by=ids
    )


def restore(card):
    """Recreate only the local rule. Never restore a grant, writing state or feedback."""
    if set(card) != set(PROFILE) | {"transition", "step_um", "qualified_by"} or any(
        card[k] != v for k, v in PROFILE.items()
    ):
        raise ValueError("incompatible skill or scope")
    if not isinstance(card["transition"], dict) or set(card["transition"]) != {
        "initial",
        "program",
        "trigger_um",
    }:
        raise ValueError("invalid transition")
    habit = Habit(**card["transition"])
    ids = card["qualified_by"]
    if (
        card["step_um"] != PROGRAMS[habit.program]
        or not isinstance(ids, list)
        or len(ids) != 4
        or not all(isinstance(x, str) and x for x in ids)
        or len(set(ids)) != 4
    ):
        raise ValueError("invalid retained program")
    return habit
