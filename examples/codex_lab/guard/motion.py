"""Counterfactual MuJoCo trajectories with the original XML and independent grading."""

import random
from functools import lru_cache

import mujoco

from examples.authoring import bench, judge, plan, policy
from weftlark.lock import require

from . import backup, decisions, design


def offsets(case):
    zeros = [[0, 0] for _ in range(policy.STEPS)]
    if case.sensor == "jitter":
        key = (
            design.SDKS.index(case.sdk) * 1000 + case.group * 10 + design.FIRST.index(case.goal)
        )
        rng = random.Random(design.SEED + key)
        for tick in range(1, policy.STEPS):
            zeros[tick] = [10 * rng.randint(-2, 2) for _ in range(2)]
    elif case.sensor == "drift":
        for tick in range(1, policy.STEPS):
            bias = 10 * round(15 * tick / 19)
            zeros[tick] = [bias, -bias]
    else:
        require(case.sensor == "clean", "unknown_sensor")
    return zeros


@lru_cache(maxsize=32)
def model(sdk, load):
    """Use the same task XML as the SDK. No graphics or SDK clock in this branch."""
    ev, xml = bench.plant(sdk, plan.scene(load, 0, 0))
    ev.close()
    compiled = mujoco.MjModel.from_xml_string(xml)
    require(
        compiled.nq == compiled.nv == compiled.nu == 2 and compiled.opt.timestep == 0.002,
        "other_plant",
    )
    return compiled


def external(case, tick):
    vec = [0.0, 0.0]
    if case.force and case.force[0] == tick:
        _, axis, mn = case.force
        vec[axis] = mn / 1000
    return vec


def measure(data):
    return [[float(x * 1e6) for x in values] for values in (data.qpos, data.qvel)]


def simulate(case, schedule, switch=None, delay=design.HANDOVER):
    """Fresh physical run for each distinct actual handover tick.

    switch=None is a diagnostic comparison only: let the unmodified table
    finish even after a position violation, to identify false interruptions.
    No such continuation is granted to the supervised skill.
    """
    plant = model(case.sdk, case.load)
    data = mujoco.MjData(plant)
    mujoco.mj_forward(plant, data)
    noise = offsets(case)
    readings, writes, truth = [], [], []
    reason = None
    for i in range(policy.STEPS):
        q = [
            round(round(float(x), 5) * 1e6) + bias
            for x, bias in zip(data.qpos, noise[i], strict=True)
        ]
        readings.append(q)
        previous = writes[-1] if writes else [0, 0]
        if switch is not None:
            reason = decisions.forced(i, q, case.goal)
            if reason:
                break
        if switch is None or i < switch:
            values = schedule[i]
        elif i < switch + delay or i == 0:
            values = previous
        else:
            values = backup.command(case.goal, readings, writes)
        require(
            all(
                type(x) is int and x % 10 == 0 and abs(x) <= 18000 and abs(x - y) <= 18000
                for x, y in zip(values, previous, strict=True)
            ),
            "invalid_write",
        )
        data.qfrc_applied[:] = external(case, i)
        data.ctrl[:] = [v / 1e6 for v in values]
        mujoco.mj_step(plant, data, nstep=25)
        writes.append(values)
        truth.append(measure(data))
    return dict(
        q=readings,
        writes=writes,
        truth=truth,
        reason=reason,
        grade=judge.grade(truth, case.goal),
    )


def violation(truth, goal):
    for k, (pos, vel) in enumerate(truth, 1):
        if max(map(abs, pos)) > policy.TRAVEL:
            return k
        if k >= 17 and (
            any(abs(x - g) > policy.TOLERANCE for x, g in zip(pos, goal, strict=True))
            or max(map(abs, vel)) > judge.SPEED
        ):
            return k
    return None


def outcome(grade):
    marks = [grade[k] for k in ("target", "constraints", "history")]
    return "failure" if "fail" in marks else "unknown" if "unknown" in marks else "success"
