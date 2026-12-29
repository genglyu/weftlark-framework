"""A local table-driven skill. Its only feedback is the tool encoder."""

from dataclasses import dataclass
from typing import NamedTuple

TARGET_UM = 120_000
WARNING_UM = 9_500
PROGRAMS = {"quick": 2_400, "normal": 1_600, "gentle": 700}


class Feedback(NamedTuple):
    """One completed control interval in the local provider's memory."""

    setpoint: int
    encoder: int

    def concerning(self):
        return abs(self.setpoint - self.encoder) > WARNING_UM


@dataclass(frozen=True)
class Program:
    """A named, immutable procedure. No run, grant or prior observation is kept here."""

    name: str
    revision = "1"
    steps = PROGRAMS

    def __post_init__(self):
        if self.name not in self.steps:
            raise ValueError("unknown local program")

    def next_target(self, previous):
        if not 0 <= previous < TARGET_UM:
            raise ValueError("stroke already complete or outside its starting range")
        remaining = TARGET_UM - previous
        return previous + min(self.steps[self.name], max(100, remaining // 8), remaining)


@dataclass(frozen=True)
class RecoveryProgram(Program):
    """A separately bound revision. Only this revision understands the extra step."""

    revision = "2"
    steps = {**PROGRAMS, "fine": 500}


@dataclass(frozen=True)
class Habit:
    """One local transition. Applies only before asking for a fresh decision."""

    initial: str
    program: str
    trigger_um: int

    def __post_init__(self):
        if (
            self.initial not in PROGRAMS
            or self.program not in PROGRAMS
            or PROGRAMS[self.program] >= PROGRAMS[self.initial]
            or type(self.trigger_um) is not int
            or not 0 < self.trigger_um < WARNING_UM
        ):
            raise ValueError("invalid local transition")

    def matches(self, program, frame):
        return (
            program.name == self.initial
            and self.trigger_um <= frame.setpoint - frame.encoder <= WARNING_UM
        )
