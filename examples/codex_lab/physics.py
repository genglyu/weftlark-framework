"""Second calculation for this uncoupled, contact-free, zero-gravity fixture.

Only command receipts, fixture constants and scenario enter the recurrence.
No MuJoCo state is fed back into the calculation.
"""

import math

from examples.authoring import bench, judge, policy, study
from weftlark.lock import Archive, parse, require


def integrate(row, evidence):
    scene = row["scene"]
    masses = [g * scene["load"] / 1_000_000 for g in bench.MASSES_G[row["sdk"]]]
    require(len(masses) == 2 and min(masses) > 0, "unknown_plant")
    dt = 0.002
    stiffness = (0, 0) if scene["fault"] == "unpowered" else (17, 23)
    damping = (0.22, 0.29)
    q, v = [0.0, 0.0], [0.0, 0.0]
    errors = []
    samples = []
    commands = [e["values"] for e in evidence["log"] if e["op"] == "commit"]
    require(len(commands) == row["commands"] == row["receipts"] > 0, "wrong_receipts")
    for command, truth in zip(commands, evidence["truth"], strict=True):
        require(len(command) == 2 and max(map(abs, command)) <= 18_000, "bad_input")
        # 25 semi-implicit Euler steps per sample, with damping implicit in v.
        # Positions and velocities stay in micrometres and micrometres/s.
        for _ in range(25):
            for a in (0, 1):
                m = masses[a]
                force = stiffness[a] * (command[a] - q[a])
                v[a] = (m * v[a] + dt * force) / (m + dt * damping[a])
                q[a] += dt * v[a]
        samples.append((q[:], v[:]))
        for actual, recorded in zip((q, v), truth, strict=True):
            for x, y in zip(actual, recorded, strict=True):
                diff = abs(x - y)
                require(math.isfinite(diff) and diff <= 1e-6, "dynamics_mismatch")
                errors.append(diff)
    verdict = judge.grade(samples, scene["goal"])
    for field in ("target", "constraints", "history"):
        require(verdict[field] == row["grade"][field], "independent_grade_mismatch")
    return max(errors)


def records(data):
    if isinstance(data, dict):
        if {"run", "sdk", "grade", "evidence"} <= data.keys():
            yield data
        else:
            for value in data.values():
                yield from records(value)
    elif isinstance(data, list):
        for value in data:
            yield from records(value)


def archives(root):
    target = root / "retune"
    for f in ("practice.json", "test.json"):
        yield Archive(target / "objects"), study.load(target, f)
    for sdk in bench.MASSES_G:
        lab = root / f"{sdk}-lab"
        local = Archive(lab / "objects")
        # practice.json already includes the three scans referenced by study.json.
        for f in ("practice.json", "review.json"):
            yield local, study.load(lab, f)
        restore = study.load(lab, "restore.json")
        yield Archive(lab / "runtime/objects"), restore["restart"]
        yield local, restore["rollback"]
        controls = root / f"{sdk}-controls"
        yield Archive(controls / "objects"), study.load(controls, "controls.json")


def standard(root, total):
    checked = set()
    peak = 0.0
    for store, data in archives(root):
        for row in records(data):
            require(row["pin"] not in checked, "duplicate_trajectory")
            checked.add(row["pin"])
            evidence = parse(store.read(row["evidence"]))
            require(evidence["row"] | dict(evidence=row["evidence"]) == row, "bad_row")
            peak = max(peak, integrate(row, evidence))
    require(len(checked) == total and policy.TICK == 50_000_000, "incomplete_review")
    return peak
