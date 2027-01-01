"""Receiver's offline test for a *nominal* command under partial identification.

This is a domain example. Call only on audited captures of one unchanged
installation and one stable episode. No labels, IDs or simulator parameters.
"""
from dataclasses import dataclass

FIT_POINTS = ((0, 0), (90, 0), (-90, 0), (0, 90), (0, -90), (75, 75))


def pair(q):
    return (isinstance(q, (list, tuple)) and len(q) == 2
            and all(type(c) is int and abs(c) <= 100 for c in q))


def valid(row):
    return (isinstance(row, (list, tuple)) and len(row) == 4 and pair(row[:2])
            and all(type(x) is int for x in row[2:]))


def response(model, q):
    a, b, c = model
    n, remainder = divmod(a*q[0] + b*q[1] + 100*c, 100)
    return n + (remainder > 50 or (remainder == 50 and n % 2))


def coefficients(rows, axis):
    # The zero measurement gives three possible integer intercepts. Each
    # axial reading constrains a slope to a short integer interval, including
    # both half-way ties. Test exact rounding against all six readings.
    def rates(delta):
        return range(-((150 - 100*delta) // 90), (100*delta + 150) // 90 + 1)

    for c in range(rows[0][axis]-1, rows[0][axis]+2):
        for a in rates(rows[1][axis]-c):
            for b in rates(rows[3][axis]-c):
                m = (a, b, c)
                if all(abs(response(m, r) - r[axis]) <= 1 for r in rows):
                    yield m


def encloses(points, excluded):
    if not points:
        return False
    us, vs = zip(*points)
    left, right, low, high = min(us), max(us), min(vs), max(vs)
    return any(left <= u <= right and low <= v <= high for u, v in excluded)


@dataclass(frozen=True)
class Explanation:
    model: tuple
    inside: tuple
    outside: tuple

    def necessarily_outside(self, q):
        # Every plausible patch containing q must contain this whole box.
        # If there are no positive samples a single-point patch is possible.
        return encloses((*self.inside, q), self.outside)


def horizontal(model, rows):
    inside, outside, shifts = [], [], []
    for r in rows:
        d = r[2] - response(model, r)
        # For |shift| >= 3 and noise <= 1 the two cases are disjoint.
        if abs(d) <= 1:
            outside.append(tuple(r[:2]))
        else:
            inside.append(tuple(r[:2]))
            shifts.append(d)
    if shifts:
        low, high = max(shifts)-1, min(shifts)+1
        if low > high or (low > -3 and high < 3) or encloses(inside, outside):
            return None
    return Explanation(model, tuple(inside), tuple(outside))


@dataclass(frozen=True)
class Coverage:
    x: tuple
    y: tuple

    @classmethod
    def build(cls, calibration, rows, *, contract_confirmed):
        """Require independent confirmation of the complete model contract.

        The pre-change calibration cannot mark any current command normal.
        Missing, inconsistent or unverified evidence preserves no permission.
        """
        if (contract_confirmed is not True or not isinstance(calibration, (list, tuple))
                or not isinstance(rows, (list, tuple)) or not rows
                or not all(valid(r) for r in (*calibration, *rows))
                or tuple(tuple(r[:2]) for r in calibration) != FIT_POINTS):
            return cls((), ())
        x = tuple(e for m in coefficients(calibration, 2)
                  if (e := horizontal(m, rows)) is not None)
        y = tuple(m for m in coefficients(calibration, 3)
                  if all(abs(response(m, r)-r[3]) <= 1 for r in rows))
        return cls(x, y)

    def check(self, command, goal):
        if not self.x or not self.y:
            return "unproved"
        if command is None:
            return "no_proposal"
        if not pair(command) or not pair(goal) or max(map(abs, goal)) > 55:
            return "invalid"
        if not all(e.necessarily_outside(command) for e in self.x):
            return "possibly_affected"
        if (any(abs(response(e.model, command)-goal[0]) > 4 for e in self.x)
                or any(abs(response(m, command)-goal[1]) > 4 for m in self.y)):
            return "uncertain_position"
        return "supported"
