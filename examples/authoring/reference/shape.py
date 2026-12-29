"""Identify damped modes from the workspace step logs and shape goal increments.

This author-side experiment uses only Python's standard library. It never
contacts a simulator. A motion is a sum of delayed steps fitted separately
on each slide. Repeating the filter reduces sensitivity to a shifted mode.
"""

import cmath
import json
import math
from pathlib import Path


def require(ok):
    if not ok:
        raise ValueError("need a contiguous, nonzero underdamped step from rest")


def identify(log, axis, period):
    samples, writes = log["observations"], log["writes"]
    target = log["goal_um"][axis]
    require(target and len(samples) == len(writes) + 1 and len(samples) >= 8)
    require(all(r["t_ns"] == i * period for i, r in enumerate(samples)))
    require(
        all(
            r["command_um"][axis] == target and r["t_ns"] == i * period
            for i, r in enumerate(writes)
        )
    )
    step = [r["q_um"][axis] / target for r in samples]
    require(step[0] == 0)
    e = [v - 1 for v in step]
    # Least squares for e[n] = a e[n-1] + b e[n-2].
    x, y, z = e[1:-1], e[:-2], e[2:]

    def dot(u, v):
        return sum(i * j for i, j in zip(u, v, strict=True))

    xx, yy, xy, xz, yz = dot(x, x), dot(y, y), dot(x, y), dot(x, z), dot(y, z)
    det = xx * yy - xy * xy
    require(det > 1e-8)
    a = (xz * yy - yz * xy) / det
    b = (yz * xx - xz * xy) / det
    residual = max(abs(w - a * u - b * v) for u, v, w in zip(x, y, z, strict=True))
    pole = (a + cmath.sqrt(a * a + 4 * b)) / 2
    require(pole.imag > 0 and abs(pole) < 1 and residual < 0.005)
    while len(step) <= 20:
        step.append(1 + a * (step[-1] - 1) + b * (step[-2] - 1))
    return pole, residual, step


def cancel(pole):
    # Positive delayed increments at 0, m and m+1 whose complex sum vanishes.
    m = math.floor(math.pi / cmath.phase(pole))
    u, v = pole**-m, pole ** -(m + 1)
    weights = [(u.conjugate() * v).imag * -1, v.imag, -u.imag]
    require(min(weights) >= -1e-10)
    w = [max(0.0, x) / sum(weights) for x in weights]
    return [w[0]] + [0.0] * (m - 1) + w[1:]


def convolve(left, right):
    result = [0.0] * (len(left) + len(right) - 1)
    for i, x in enumerate(left):
        for j, y in enumerate(right):
            result[i + j] += x * y
    return result


def profile(models, indices, width):
    increments = [1 / width] * width
    for i in indices:
        increments = convolve(increments, cancel(models[i][0]))
    if len(increments) > 17:
        return None
    return [round(1000 * sum(increments[:k])) for k in range(1, 21)]


def predictions(logs, models, gains, axis):
    # Superpose the measured responses, extending short tails by recurrence.
    # A finite difference is an estimate only, not a speed certificate.
    errors, rates = [], []
    for log, (_, _, response) in zip(logs, models, strict=True):
        target = log["goal_um"][axis]
        u = [0] + [round(target * g / 10000) * 10 for g in gains]
        du = [u[i + 1] - u[i] for i in range(20)]
        q = [sum(du[i] * response[k - i] for i in range(k)) for k in range(21)]
        errors.extend(abs(q[k] - target) for k in range(17, 21))
        rates.extend(abs(q[k] - q[k - 1]) / 0.05 for k in range(17, 21))
    return [round(max(errors), 1), round(max(rates), 1)]


def main():
    config = json.loads(Path("robot_config/config.json").read_bytes())
    period = int(config["tick_ns"])
    logs = [json.loads(p.read_bytes()) for p in sorted(Path("perception").glob("step*.json"))]
    require(period == 50000000 and len(logs) == 3)
    axes = [[identify(log, axis, period) for log in logs] for axis in range(2)]
    knowledge = dict(
        runs=[log["run"] for log in logs],
        hypothesis="Each slide is approximately linear and independent at these amplitudes. "
        "Split the command near each measured half-period. Repeat to tolerate load variation.",
        limits="Only these step traces from rest. Coupling, saturation or a new load may change "
        "the modes. A short fit cannot establish independence.",
        falsifier="With a new sign or load, reject a table if the tail position misses by "
        "over 300 um or independent speed exceeds 4000 um/s. Missing samples require review.",
        half_period_ticks=[
            [round(math.pi / cmath.phase(p), 4) for p, _, _ in models] for models in axes
        ],
        max_step_fit_residual=max(r for models in axes for _, r, _ in models),
        prediction_units="Worst practice error (um), then finite-difference speed (um/s)",
        alternatives=[],
    )
    candidates = []
    # One simple ramp, single cancellation and filters spanning the observed traces.
    for indices, width in [
        ([], 12),
        ([0], 1),
        ([0, 0], 1),
        ([1, 2], 1),
        ([0, 0], 2),
        ([1, 2], 2),
        ([0, 0], 3),
        ([1, 2], 3),
        ([0, 1, 2], 1),
        ([0, 1, 2], 2),
    ]:
        profiles = [profile(models, indices, width) for models in axes]
        if None in profiles:
            continue
        table = list(map(list, zip(*profiles, strict=True)))
        if table in candidates:
            continue
        candidates.append(table)
        knowledge["alternatives"].append(
            dict(
                filter_sources=indices,
                smoothing=width,
                predicted=[predictions(logs, axes[i], profiles[i], i) for i in range(2)],
            )
        )
    Path("skills/candidate").write_text(json.dumps(dict(tables=candidates)) + "\n")
    Path("knowledge/modes.json").write_text(json.dumps(knowledge, indent=2) + "\n")
    print(knowledge["half_period_ticks"])
    for i, item in enumerate(knowledge["alternatives"]):
        print(i, item)


if __name__ == "__main__":
    main()
