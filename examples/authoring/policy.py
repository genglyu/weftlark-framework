"""Fixed local player and monitor. No workspace, model, scoring or file access."""

from weftlark.lock import canonical, parse, require
from weftlark.sim.native import Action, Attention

TICK = 50_000_000
STEPS = 20
WINDOW = 4
TOLERANCE = 300  # micrometres
TRAVEL = 32_000
TARGET_LIMIT = 15_000
UNITY = [1000, 1000]
BASELINE = [UNITY] * STEPS
FORMAT = "slide.ratios.v1"


def validate(table):
    """The lab accepts a finite table of per-mille gains for two known slides."""
    require(
        type(table) is list
        and len(table) == STEPS
        and all(
            type(row) is list
            and len(row) == 2
            and all(type(v) is int and 0 <= v <= 1200 for v in row)
            for row in table
        )
        and table[-WINDOW:] == [UNITY] * WINDOW,
        "invalid_motion",
    )
    return table


def candidates(payload, *, budget):
    """Accept data only. The experiment budget belongs to this receiving lab."""
    data = parse(payload)
    require(isinstance(data, dict) and data.keys() == {"tables"}, "invalid_payload")
    tables = data["tables"]
    require(isinstance(tables, list) and 0 < len(tables) <= budget, "practice_budget")
    require(len({canonical(validate(t)) for t in tables}) == len(tables), "duplicate_motion")
    return tables


def player(memory, goal):
    """Instantiate from the exact bytes pinned at installation."""
    table = validate(parse(memory))
    require(
        len(goal) == 2 and all(type(v) is int and abs(v) <= TARGET_LIMIT for v in goal),
        "goal_range",
    )
    frames = [
        tuple(10 * round(v * gain / 10_000) for v, gain in zip(goal, row, strict=True))
        for row in table
    ]

    def decide(now, reading):
        i = now // TICK
        until = (STEPS + 2) * TICK
        if reading is None:
            return Attention("no_state", until)
        if any(abs(x) > TRAVEL for x in reading.values):
            return Attention("travel", until)
        if i > STEPS - WINDOW and any(
            abs(x - g) > TOLERANCE for x, g in zip(reading.values, goal, strict=True)
        ):
            return Attention("unsettled", until)
        return Action(frames[i], now + 2 * TICK)

    return decide
