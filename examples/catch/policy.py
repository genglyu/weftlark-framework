"""Only this module and the chosen program are needed for the local skill."""

from dataclasses import dataclass

from weftlark.sim.native import Action, Attention

MS = 1_000_000
STEP = 2 * MS
WINDOW = 210 * MS
REVIEW = 380 * MS
THRESHOLD = 180
CLOSE = (63_400, 54_800, 46_200, 37_600, 29_000)


@dataclass(frozen=True)
class Program:
    ray_mm: int
    delay_ms: int
    consecutive: int
    # Predefined symmetric motion. The search only changes the trigger and timing.
    positions_um: tuple[int, ...] = CLOSE

    def __post_init__(self):
        if not all(
            type(n) is int and n > 0 for n in (self.ray_mm, self.delay_ms, self.consecutive)
        ):
            raise ValueError("invalid trigger program")
        if (
            self.delay_ms * MS % STEP
            or tuple(self.positions_um) != CLOSE
            or any(type(x) is not int for x in self.positions_um)
        ):
            raise ValueError("wrong motion table or timing")
        object.__setattr__(self, "positions_um", CLOSE)


class Catch:
    def __init__(self, program):
        self.program = program
        self.last_dark = self.first = self.trigger = self.start = None
        self.count = self.sent = 0

    def step(self, now, reading):
        if self.trigger is None:
            if now >= WINDOW:
                return Attention("no_frame" if self.last_dark is None else "no_edge", REVIEW)
            if reading is None:
                return None
            t = reading.sampled_ns
            if reading.values[0] < THRESHOLD:
                self.last_dark = t
                self.count = 0
                return None
            if self.last_dark is None:
                return Attention("already_white", REVIEW)
            if self.count == 0:
                self.first = t
            if t - self.last_dark != (self.count + 1) * STEP:
                return Attention("broken_sequence", REVIEW)
            self.count += 1
            if self.count < self.program.consecutive:
                return None
            self.trigger = t
            self.start = self.first + self.program.delay_ms * MS

        if self.sent == len(self.program.positions_um):
            return None
        due = self.start + self.sent * STEP
        if now < due:
            return None
        if now != due:
            return Attention("late_trigger", REVIEW)
        x = self.program.positions_um[self.sent]
        self.sent += 1
        return Action((-x, x), now + 2 * STEP)
