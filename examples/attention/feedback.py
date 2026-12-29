"""Visual motion hypotheses. No simulator state, target coordinates or truth labels."""

from dataclasses import dataclass

from examples.visual import aim, arm, exchange
from weftlark.lock import canonical, digest, require

MODEL_MPX = 2000  # half widths in thousandths of a pixel
SENSOR_MPX = 500
HELP_TICKS = 4
PULSE_MRAD = 100
MIN_DIAGNOSTIC_MRAD = 75
DIRECTION_TOLERANCE_MRAD = 20
TEST_MRAD = (10, 25, 50, 100)
SIGNS = {"positive": 1, "negative": -1}


def pose(png):
    try:
        return aim.markers(png)[:3]
    except (ValueError, OSError):
        return None


def bands(points, radius):
    return [
        dict(
            name=name + "." + axis,
            unit="mpx",
            low=round(x * 1000) - radius,
            high=round(x * 1000) + radius,
        )
        for name, z in zip(("base", "elbow", "tip"), points, strict=True)
        for axis, x in (("x", z.real), ("y", -z.imag))
    ]


def predict(before, delta, sign):
    """Only the arm is forecast. The task target can move independently."""
    base, elbow, tip = before
    turn = sign * delta[0]
    next_elbow = base + aim.rotate(elbow - base, turn)
    return (base, next_elbow, next_elbow + aim.rotate(tip - elbow, turn + delta[1]))


def choose_test(points, commanded, limits):
    """Smallest listed return motion separating opposite shoulder predictions.

    The normal mechanism may have an unknown *constant* external load. Use
    changes relative to the current image, so both hypotheses start there.
    """
    for size in TEST_MRAD:
        if not limits[0] <= commanded[0] - size <= limits[1]:
            continue
        radius = MODEL_MPX + SENSOR_MPX
        left, right = (bands(predict(points, (-size, 0), sign), radius) for sign in (1, -1))
        separation = max(
            max(a["low"] - b["high"], b["low"] - a["high"])
            for a, b in zip(left, right, strict=True)
        )
        if separation > 0:
            return -size, separation
    return None


@dataclass(frozen=True)
class Motion:
    before: tuple
    after: tuple | None
    delta: tuple
    assumed: int

    def rotation_mrad(self):
        if self.after is None or abs(self.delta[0]) < MIN_DIAGNOSTIC_MRAD:
            return None
        u, v = (a[1] - a[0] for a in (self.before, self.after))
        if min(abs(u), abs(v)) < 10:
            return None
        return 1000 * aim.angle(v / u)

    def fits(self, sign, current):
        if current is None or sign not in (-1, 1):
            return False
        expected = predict(self.before, self.delta, sign)
        return all(
            left["low"] <= right["low"] <= right["high"] <= left["high"]
            for left, right in zip(
                bands(expected, MODEL_MPX), bands(current, SENSOR_MPX), strict=True
            )
        )

    def supports(self, sign, current):
        """Both the first and fresh views must fit the entire arm."""
        return self.fits(sign, self.after) and self.fits(sign, current)


def diagnose(motion):
    """Estimate the direction from the shoulder alone. The player rechecks both links."""
    if motion is None:
        return None
    rotation = motion.rotation_mrad()
    if rotation is not None:
        for name, sign in SIGNS.items():
            if abs(rotation - sign * motion.delta[0]) <= DIRECTION_TOLERANCE_MRAD:
                return name
    return None


def advise(reason, motion, retest):
    if retest and reason == "unstable_support":
        return "probe"
    if reason == "motion_conflict":
        return diagnose(motion)
    return None


def visual_action(view, png, sign):
    """Use the previously saved visual code in a signed shoulder coordinate system."""
    require(sign in (-1, 1), "bad_sign")
    lo, hi = view["limits_mrad"][0]
    q0, q1 = view["commanded_mrad"]
    local = view | dict(
        commanded_mrad=[sign * q0, q1],
        limits_mrad=[sorted((sign * lo, sign * hi)), view["limits_mrad"][1]],
    )
    reply, _ = aim.propose(local, png)
    if reply["delta_mrad"] is None:
        return None
    reply["delta_mrad"][0] *= sign
    target, _ = exchange.resolve(
        canonical(reply), view["frame"], (q0, q1), elapsed_ns=0, timeout_ns=arm.PERIOD
    )
    return target


def expectation(owner, seq, sign, model, basis, source, initial, target, points, now):
    action = [q * 1000 for q in target]
    delta = tuple(q - p for p, q in zip(initial, target, strict=True))
    end = now + arm.PERIOD
    return (
        owner
        | source
        | dict(
            residual="1",
            seq=seq,
            model=model[sign],
            basis=basis,
            action=digest(canonical(action)),
            issued_ns=str(now),
            at_ns=str(now),
            ends_ns=str(end),
            from_ns=str(end),
            through_ns=str(end),
            until_ns=str(end + arm.PERIOD),
            bands=bands(predict(points, delta, sign), MODEL_MPX),
        )
    )


def measurement(owner, seq, source, points, now, evidence):
    return (
        owner
        | source
        | dict(
            after_seq=seq,
            evidence=evidence,
            sampled_ns=str(now),
            error_ns="0",
            ready_ns=str(now),
            quality="pass" if points is not None else "unknown",
            bands=bands(points, SENSOR_MPX) if points is not None else None,
        )
    )
