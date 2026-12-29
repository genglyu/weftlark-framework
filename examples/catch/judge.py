"""An independent lower detector and a separate, offline simulator score."""

from weftlark.sim.native import Assessment

START = 280_000_000
END = 320_000_000


def still(poses, period):
    """Check two complete intervals with all four ledges observed at 1 um resolution."""
    if [t for t, _ in poses] != [END - period, END, END + period]:
        return False
    for _, values in poses:
        if not values or len(values) != 4:
            return False
        for i, value in enumerate(values):
            side = -1 if i < 2 else 1
            if type(value) is not int or not 28998 <= side * value <= 72002:
                return False
    return all(values == poses[0][1] for _, values in poses[1:])


class Witness:
    def __init__(self):
        self.initial = None
        self.window = []

    def observe(self, now, value):
        if now == 0:
            self.initial = value
        elif START <= now <= END:
            self.window.append((now, value))

    def presence(self, period):
        expected = list(range(START, END + 1, period))
        if not self.initial or self.initial[0] or [t for t, _ in self.window] != expected:
            return "unknown"
        if any(bit is None for _, bit in self.window):
            return "unknown"
        return "pass" if all(bit[0] for _, bit in self.window) else "fail"

    def grade(self, period, final=None):
        grade = self.presence(period)
        if grade != "pass":
            return grade
        values = [v[1] for _, v in self.window]
        if final is not None:
            values.append(final[1])
        if not all(29000 <= v <= 34000 for v in values):
            return "fail"
        # Two 50 um quantized readings can hide up to 50 um of motion.
        if any(
            (abs(a - b) + 50) * 1000 >= 0.08 * period
            for a, b in zip(values, values[1:], strict=False)
        ):
            return "fail"
        return "pass"

    def assessment(self, now, period, final, *, stopped):
        target = "unknown" if final is None else ("pass" if final[0] else "fail")
        history = self.grade(period, final)
        if history == "unknown":
            target = "unknown"
        return Assessment(now, stopped, target, "pass", history)


def offline(trajectory):
    """Truth becomes available only to the offline scorer. Positions are SI."""
    tail = [(t, xyz) for t, xyz in trajectory if t >= START]
    if len(tail) < 2:
        raise ValueError("missing truth")
    held = all(abs(x) < 0.02 and abs(y) < 0.02 and 0.063 < z < 0.075 for _, (x, y, z) in tail)
    return (
        held
        and max(
            abs(p[2] - q[2]) * 1e9 / (t - s)
            for (s, p), (t, q) in zip(tail, tail[1:], strict=False)
        )
        < 0.08
    )
