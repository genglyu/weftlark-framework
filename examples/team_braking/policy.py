"""The same stopping objective, solved by a search or a local specialized program.

Speeds are integer cm/s, distances are m. These are toy policies, not actuator
interfaces. Both use only estimates, the vehicle's calibration and a new goal.
"""

from math import isfinite, sqrt

MIN_U, MAX_U = 25, 250
SQUARES = tuple(u * u for u in range(MIN_U, MAX_U + 1))


def coefficient(k_hat, gain):
    scale = k_hat * (gain / 100.0) ** 2
    if not (isfinite(scale) and scale > 0):
        raise ValueError("invalid braking estimate")
    return scale


def search(k_hat, gain, target):
    """Evaluate the entire permitted action set. Break ties toward lower speed."""
    scale = coefficient(k_hat, gain)
    if not (isfinite(target) and target > 0):
        raise ValueError("invalid stopping distance")
    best = float("inf")
    chosen = MIN_U
    for u, square in enumerate(SQUARES, MIN_U):
        error = abs(scale * square - target)
        if error < best:
            chosen, best = u, error
    return chosen


def _solve(scale, target):
    # Distance is strictly increasing on the action interval. On either side
    # of its real root, the closest feasible speed minimizes distance error.
    if not (isfinite(target) and target > 0):
        raise ValueError("invalid stopping distance")
    if target <= scale * (MIN_U * MIN_U):
        return MIN_U
    if target >= scale * (MAX_U * MAX_U):
        return MAX_U
    lo = int(sqrt(target / scale))
    hi = lo + 1
    return lo if abs(scale * (lo * lo) - target) <= abs(scale * (hi * hi) - target) else hi


def command(k_hat, gain, target):
    """Learning-time policy while the estimate is changing."""
    return _solve(coefficient(k_hat, gain), target)


def compile_policy(k_hat, gain):
    """Specialize once per vehicle, surface and estimate, without seeing goals."""
    scale = coefficient(k_hat, gain)

    def choose(target):
        return _solve(scale, target)

    return choose
