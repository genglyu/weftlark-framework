"""One local rescue policy shared by every monitor in this simulation.

The rescue is deliberately separate from the old skill and its judge. Only
the servo design, 20 Hz clock, past writes and quantized positions are known.
No access to a case, original calibration, hidden mass, force or true velocity.
"""

from functools import lru_cache

import numpy as np

from weftlark.lock import require

SETTLE = 17
LIMIT = 18000
# Each axis gets the same candidate range, in kg. The actual loads need not
# fall on this grid. These are fallback model parameters, not monitor inputs.
MASSES = np.arange(40, 851, dtype=float) / 1000


@lru_cache(maxsize=2)
def models(axis):
    """Sample the implicit-damping servo model over one full observation period."""
    dt = 0.002
    k, b = ((17, 0.22), (23, 0.29))[axis]
    x = MASSES / (MASSES + dt * b)
    y = -dt * k / (MASSES + dt * b)
    step = np.stack((1 + dt * y, dt * x, y, x), axis=1).reshape(-1, 2, 2)
    f = np.linalg.matrix_power(step, 25)
    g = np.array([1, 0]) - f[:, :, 0]
    # A scalar second-order difference equation eliminates the unknown velocity.
    a = np.trace(f, axis1=1, axis2=2)
    d = np.linalg.det(f)
    c = f[:, 0, 1] * g[:, 1] - f[:, 1, 1] * g[:, 0]
    return f, g, a, d, c


def estimate(axis, q, u):
    f, g, a, d, c = models(axis)
    # Clip each residual's contribution so one impulse does not dominate
    # the estimate for the rest of the move. The very first step starts at rest.
    error = np.minimum(100, np.abs(g[:, 0] * u[0] - q[1]))
    for i in range(1, len(u)):
        prediction = a * q[i] - d * q[i - 1] + c * u[i - 1] + g[:, 0] * u[i]
        error += np.minimum(100, np.abs(prediction - q[i + 1]))
    j = int(np.argmin(error))
    mat, gain = f[j], g[j]
    prev_v = (q[-1] - mat[0, 0] * q[-2] - gain[0] * u[-1]) / mat[0, 1]
    v = mat[1, 0] * q[-2] + mat[1, 1] * prev_v + gain[1] * u[-1]
    return mat, gain, v


def correct(axis, goal, q, u):
    n = SETTLE - len(u)
    value = goal
    if n > 0:
        f, g, v = estimate(axis, q, u)
        # Find the minimum squared setpoint deviation from holding the goal
        # that could null the error at sample 17. Recompute after every write.
        state = np.array([q[-1] - goal, v])
        effect = g.reshape(2, 1)
        for _ in range(n - 1):
            effect = np.column_stack((f @ effect, g))
        units = np.array([300, 4000])
        residual = np.linalg.matrix_power(f, n) @ state
        controls = np.linalg.lstsq(effect / units[:, None], -residual / units, rcond=None)[0]
        value += float(controls[0])
    # Both absolute bounds and maximum step are enforced at the command grid.
    return min(LIMIT, u[-1] + LIMIT, max(-LIMIT, u[-1] - LIMIT, round(value / 10) * 10))


def command(goal, readings, writes):
    require(
        0 < len(writes) < 20 and len(readings) == len(writes) + 1 and readings[0] == [0, 0],
        "bad_history",
    )
    return [
        correct(j, goal[j], [x[j] for x in readings], [u[j] for u in writes]) for j in (0, 1)
    ]
