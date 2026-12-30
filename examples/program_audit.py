"""Read two pinned one-look programs as data and recount a separate frozen trial table.

No imported controller, code execution, scene loading, simulation or device I/O.
The compact schedule audit starts *after* a caller supplies an integer start tick.
"""

import argparse
import ast
import csv
import hashlib
import io
import json
import math
from pathlib import Path

FILES = {
    "365b.py": "03f54aafa3c4c2de609832a572a0e46242929403bbbad74af00d6ce09f8cab3b",
    "365b-thick.py": "856e02999b8ace66e52a9cb970f21fcc03d5f7cbc7e811b0c8d4696e3ff6c19e",
    "eval.py": "9130a1f182bdc7e12cc4635c536236ebbe925ad14209e1d6a874ff2af6d86205",
    "dex5s.csv": "064374a3fd439ea8b6a69cacbb3dc51a7e918ed4e24503c395ae9cd61ee58cdc",
}
RANGES = {"default": (845230, 128), "new": (900000, 1024)}
KEYS = ("base", "thick", "adjusted")
POSES, AXES, REPEAT, PERIOD_MS = 8, 22, 6, 20
TICKS = POSES * REPEAT


def pinned(path):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != FILES[path.name]:
        raise ValueError(f"not the reviewed artifact: {path.name}")
    return data.decode("utf-8")


def extract(source):
    tree = ast.parse(source)
    (literal,) = [n for n in ast.walk(tree) if isinstance(n, ast.Constant) and type(n.value) is str]
    if len(literal.value) != POSES * AXES:
        raise ValueError("incomplete pose table")
    # The verified evaluator interprets one integer level as 14 milliradians.
    table = [((ord(c) + 26) % 226 - 127) * 14 for c in literal.value]
    literal.value = ""
    return ast.dump(tree), [table[p::POSES] for p in range(POSES)]


def schedule(poses):
    """Finite schedule over the explicit integer phase, including the wrap edge."""
    if len(poses) != POSES or any(len(p) != AXES for p in poses):
        raise ValueError("invalid dimensions")
    # Identity of the phase can matter even when two poses have equal values.
    rotations = set()
    steps = []
    for start in range(TICKS):
        order = tuple((start + i) % TICKS // REPEAT for i in range(TICKS))
        rotations.add(order)
        if any(order.count(p) != REPEAT for p in range(POSES)):
            raise ValueError("wrong dwell time")
        for i, p in enumerate(order):
            edge = zip(poses[p], poses[order[i - 1]], strict=True)
            steps.append(max(abs(a - b) for a, b in edge))
    values = sum(poses, [])
    return dict(
        poses=POSES,
        axes=AXES,
        distinct_start_schedules=len(rotations),
        tick_ms=PERIOD_MS,
        cycle_ms=TICKS * PERIOD_MS,
        checks=len(steps),
        min_mrad=min(values),
        max_mrad=max(values),
        max_cyclic_step_mrad=max(steps),
        max_initial_from_zero_mrad=max(map(abs, values)),
    )


def compare(table):
    cases = [0] * 4
    for before, after in table:
        if before not in (0, 1) or after not in (0, 1):
            raise ValueError("missing pass flag")
        cases[before * 2 + after] += 1
    failed, gained, lost, kept = cases
    n = gained + lost
    p = min(1.0, 2 * sum(math.comb(n, i) for i in range(min(gained, lost) + 1)) / 2**n)
    return dict(
        both_pass=kept,
        gained=gained,
        lost=lost,
        both_fail=failed,
        net=gained - lost,
        exact_two_sided_p=round(p, 7),
    )


def recount(rows, ranges):
    groups = {key: {} for key in ranges}
    for row in rows:
        key, seed = row["suite"], int(row["seed"])
        if key not in groups or seed in groups[key]:
            raise ValueError("unexpected cohort or duplicate seed")
        groups[key][seed] = [int(row[k + "_pass"]) for k in KEYS]
    result = {}
    for key, (first, count) in ranges.items():
        if groups[key].keys() != set(range(first, first + count)):
            raise ValueError("not the archived seed range")
        trials = list(groups[key].values())
        result[key] = dict(
            first=first,
            n=count,
            passed=dict(zip(KEYS, map(sum, zip(*trials, strict=True)), strict=True)),
            diameter=compare((a, b) for a, b, _ in trials),
            retuning=compare((b, c) for _, b, c in trials),
        )
    return result


def audit(unitree, trials):
    original, adjusted = (pinned(unitree / name) for name in ("365b.py", "365b-thick.py"))
    pinned(unitree / "eval.py")
    base, a = extract(original)
    changed, b = extract(adjusted)
    if base != changed:
        raise ValueError("changes outside the table")
    delta = [[abs(x - y) for x, y in zip(p, q, strict=True)] for p, q in zip(a, b, strict=True)]
    counts = recount(csv.DictReader(io.StringIO(pinned(trials))), RANGES)
    return dict(
        sha256=FILES,
        input_bytes=[len(x.encode("utf-8")) for x in (original, adjusted)],
        same_ast_outside_table=True,
        diff=dict(
            changed_targets=sum(x > 0 for x in sum(delta, [])),
            changed_axes=sum(any(col) for col in zip(*delta, strict=True)),
            max_change_mrad=max(sum(delta, [])),
        ),
        integer_schedule=dict(base=schedule(a), adjusted=schedule(b)),
        cohorts=counts,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("unitree", type=Path, help="pinned upstream unitree directory")
    parser.add_argument("trials", type=Path, help="Astra-hand reports/pen/dex5s.csv")
    args = parser.parse_args()
    print(json.dumps(audit(args.unitree, args.trials), sort_keys=True, indent=2))
