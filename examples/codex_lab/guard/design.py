"""Predeclared motion cases. No condition identifier goes into a model request."""

from dataclasses import dataclass
from pathlib import Path

from weftlark.lock import canonical, digest, parse, require

FIXTURE = Path(__file__).resolve().parents[3] / "docs/validation/codex/guard"
SDKS = ("SharpaWave", "ShadowHand")
CENTERS = tuple(range(900, 2701, 200))
SHIFTS = (0, -6, 6, -12, 12, -17, 17, -23, 23, -32, 32)
FIRST = ((14200, -14700), (-3600, 4500), (10200, 8200))
LATER = ((14900, -14300), (-7600, 13800), (12300, 7100))
# Each temporary force lasts one 50 ms interval. Both signs are tested.
PULSES = ((4, 0, 40), (10, 1, 70), (15, 0, 40), (19, 1, 70))
NOISE = ("jitter", "drift")
SEED = 721938
HANDOVER = 1
RULES = ("original", "separate", "motion", "projection", "a", "b", "c")


@dataclass(frozen=True)
class Case:
    sdk: str
    group: int
    shift: int
    goal: tuple[int, int]
    force: tuple[int, int, int] | None = None  # interval index, axis, mN
    sensor: str = "clean"

    @property
    def block(self):
        return self.sdk, self.group, self.shift

    @property
    def load(self):
        return CENTERS[self.group] * (100 + self.shift) // 100

    @property
    def family(self):
        if self.force is not None:
            return "unseen" if self.force[0] == 19 else "pulse"
        return "load" if self.sensor == "clean" else self.sensor


def cases():
    for sdk in SDKS:
        for j in range(len(CENTERS)):
            for goal in FIRST:
                for shift in SHIFTS:
                    yield Case(sdk, j, shift, goal)
                for tick, axis, force in PULSES:
                    for sign in (-1, 1):
                        yield Case(sdk, j, 0, goal, (tick, axis, sign * force))
                for sensor in NOISE:
                    yield Case(sdk, j, 0, goal, sensor=sensor)


def extract(earlier):
    from .. import loads, relearn, stopping, versions, watch

    require(CENTERS == stopping.LOADS and SDKS == loads.FIXTURES, "other_setup")
    used = {
        relearn.START,
        *relearn.SCANS,
        *relearn.PRACTICE,
        relearn.QUALIFY,
        *relearn.FUTURE,
        *versions.TESTS,
        versions.CHECK,
        *watch.GOALS,
        *stopping.GOALS,
        *loads.GOALS,
    }
    require(len(set(FIRST + LATER) - used) == len(FIRST + LATER), "reused_goal")
    return {
        s: [
            row["tables"]["codex"][row["choices"]["reserve"]["choice"]]
            for row in watch.decisions(earlier, s)
        ]
        for s in SDKS
    }


def memories(earlier=None):
    raw = (FIXTURE / "tables.json").read_bytes()
    expected = "e14521faeb3a7a3d37e520ed1a33113d0dd11dd1dd116b3c81657d83648d56ca"
    require(digest(raw) == expected, "different_memories")
    tables = parse(raw)
    if earlier is not None:
        require(canonical(extract(earlier)) == canonical(tables), "other_practice")
    return tables
