"""Separate exact discrete-time checks of the authors' falsifiable predictions.

No MuJoCo trials, results from the controller, or physical outcomes are
inferred from this mathematical diagnostic. Raw A failed, so test A1 only.
"""

import argparse
import json
from collections import Counter
from functools import cache
from pathlib import Path

import numpy as np
from scipy.linalg import expm
from scipy.optimize import linear_sum_assignment

from weftlark.lock import canonical, parse, require

from . import audit, design, first, sandbox


@cache
def transition(phase, decay):
    # State is position and velocity per sample. Evaluate exactly for a
    # constant setpoint by exponentiating about that setpoint.
    return expm([[0, 1], [-(phase**2 + decay**2), -2 * decay]])


def simulate(schedule, phases, decay_ratio):
    x = np.zeros((2, 2))
    phases = tuple(phases)
    trans = np.array([transition(v, decay_ratio * v) for v in phases])
    readings = [[0, 0]]
    samples = []
    for u in schedule:
        x[:, 0] -= u
        x = (trans @ x[:, :, None])[:, :, 0]
        x[:, 0] += u
        samples.append((list(x[:, 0]), list(x[:, 1] * 20)))
        readings.append([10 * round(float(p) / 10) for p in x[:, 0]])
    return readings[:-1], samples


def severity(goal, sample):
    pos, vel = sample
    return max(
        max(abs(p - g) for p, g in zip(pos, goal, strict=True)) / 300,
        max(map(abs, vel)) / 4000,
    )


def first_request(proc, goal, schedule, readings):
    # Count only a positive monitor output. A host-forced stop alone cannot
    # fulfill a prediction about what its author could detect.
    for t, q in enumerate(readings):
        if max(map(abs, q)) > 32000:
            break
        if sandbox.call(proc, sandbox.packet(goal, schedule, readings[: t + 1]))[0]:
            return t
        if audit.hard_stop(t, q, goal):
            break
    return 20


def a1(proc):
    # 20 prior reserve tables, 21 phase pairs, 2 decays. No goal from the
    # first-action or subsequent-goal evaluations is present in this set.
    tally = Counter()
    for sdk, tables in design.memories().items():
        for idx, table in enumerate(tables):
            case = design.Case(sdk, idx, 0, (10000, -10000))
            schedule = audit.scheduled(case, table)
            for k in range(21):
                phases = ((3 + k) / 10, (23 - k) / 10)
                for ratio in (0.06, 0.16):
                    readings, samples = simulate(schedule, phases, ratio)
                    tally["n"] += 1
                    if (
                        audit.actual_fail(samples, case.goal) != 17
                        or severity(case.goal, samples[16]) < 1.25
                        or any(
                            max(abs(v[j]) for v in schedule) < 5000
                            or not any(v[j] for v in schedule[:5])
                            for j in range(2)
                        )
                    ):
                        continue
                    t = first_request(proc, case.goal, schedule, readings)
                    tally["eligible"] += 1
                    tally["by_750_ms"] += t <= 15
    return tally


def b(proc):
    goal = [10000, 10000]
    schedule = []
    for i in range(20):
        s = min(1, (i + 1) / 16)
        schedule.append([10 * round(1000 * (10 * s**3 - 15 * s**4 + 6 * s**5))] * 2)
    tally = Counter()
    for j in range(8, 37):
        readings, samples = simulate(schedule, [j / 20] * 2, 0.06)
        worst = max(severity(goal, z) for z in samples[-4:])
        tally["n"] += 1
        if worst > 1.5:
            t = first_request(proc, goal, schedule, readings)
            tally["eligible"] += 1
            tally["by_750_ms"] += t <= 15
            tally["by_800_ms"] += t <= 16
    return tally


def c(rows, same_table):
    def error(case, record):
        position = record["reference"]["truth"][-1][0]
        return max(abs(y - g) for y, g in zip(position, case.goal, strict=True))

    failed = [
        (case, row, error(case, row))
        for case, row in rows
        if audit.actual_fail(row["reference"]["truth"], case.goal) is not None
    ]
    brief = [z for z in failed if z[0].force and z[0].force[0] in (4, 10)]
    sustained = [z for z in failed if z[0].shift]
    # Leaving a row unmatched is more expensive than the largest possible
    # sum of all matched gaps. Reserve one dummy column per source row.
    penalty = (len(brief) + 1) * 100000
    matrix = np.full((len(brief), len(sustained) + len(brief)), float(penalty))
    matrix[:, : len(sustained)] *= 2
    for i, (a, _, x) in enumerate(brief):
        for j, (b, _, y) in enumerate(sustained):
            if (a.sdk, a.goal) != (b.sdk, b.goal) or (same_table and a.group != b.group):
                continue
            if abs(x - y) <= max(20, 0.1 * max(x, y)):
                matrix[i, j] = abs(x - y)
    picked = linear_sum_assignment(matrix)
    counts = Counter()
    for i, j in zip(*picked, strict=True):
        if j >= len(sustained):
            continue
        require(matrix[i, j] < penalty, "bad_pair")
        x = brief[i][1]["exits"]["c"]["practice"]
        y = sustained[j][1]["exits"]["c"]["practice"]
        counts["pairs"] += 1
        counts["temporary"] += x
        counts["sustained"] += y
        counts["temporary_only"] += x and not y
        counts["sustained_only"] += y and not x
    return dict(available=[len(brief), len(sustained)], **counts)


def report(root):
    rows = [pair for s in design.SDKS for pair in first.read(root, s)]
    with sandbox.group(("a1", "b")) as procs:
        return dict(
            exact=dict(a1=a1(procs["a1"]), b=b(procs["b"])),
            paired=dict(c=c(rows, False), c_same_table=c(rows, True)),
        )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("--compare", type=Path)
    args = cli.parse_args()
    result = report(args.root)
    if args.compare:
        require(
            canonical(result) == canonical(parse(args.compare.read_bytes())), "changed_claims"
        )
    print(json.dumps(result, sort_keys=True, indent=2))
