"""Host-side commissioning on a separate MjData at reference positions.

No active drop data is read or advanced. These tests check selected points
of an ideal geometric sensor model, never a real-world measurement claim.
"""

import math

import mujoco as mj

from .hardware import DEPTH, SWITCH


def fixture_ok(model):
    ball = model.geom("white")
    return (
        model.opt.timestep == 0.002
        and tuple(model.opt.gravity) == (0, 0, -9.81)
        and ball.type[0] == mj.mjtGeom.mjGEOM_SPHERE
        and ball.size[0] == 0.020
        and min(ball.rgba[:3]) >= 0.8
        and model.nmocap == 2
        and model.body("left").mocapid[0] == 0
        and model.body("right").mocapid[0] == 1
    )


def _geometry(device, data, channels):
    site_positions = [data.site_xpos[s].tolist() for s in device.sites]
    vectors = [data.site_xmat[s].reshape(3, 3)[:, 2].tolist() for s in device.sites]
    expected = [[x / 1000 for x in ch["origin_mm"]] for ch in channels]
    return (
        all(device.plant.model.site_bodyid[s] == 0 for s in device.sites)
        and len(expected) == len(site_positions)
        and all(math.dist(p, e) <= 1e-12 for p, e in zip(site_positions, expected, strict=True))
        and all(
            math.dist(v, ch["axis"]) <= 1e-12 for v, ch in zip(vectors, channels, strict=True)
        )
    )


def _targets(product):
    if product == DEPTH:
        for um in (29000, 31000, 34000):
            yield (0.0, 0.0, (100000 - um) / 1e6), um / 1e6
        yield (0.0, 0.0, 0.25), 0.0
    elif product == SWITCH:
        yield (0.0, 0.0, 0.205), True
        yield (0.030, 0.0, 0.205), False
    else:
        for i, x in enumerate((0.030, 0.0, -0.030)):
            expected = tuple(180000 if i == j else None for j in range(3))
            yield (x, 0.0, 0.205), expected
        yield (0.0, 0.0, 0.25), (None, None, None)


def commission(device, schema):
    model = device.plant.model
    scratch = mj.MjData(model)
    mj.mj_forward(model, scratch)
    mounted = _geometry(device, scratch, schema["channels"])
    passed = mounted and fixture_ok(model) and device.period >= 2_000_000
    trials = []
    for position, expected in _targets(device.product):
        scratch.qpos[:3] = position
        mj.mj_forward(model, scratch)
        raw, value = device.read(scratch)
        ok = abs(value - expected) <= 1e-9 if device.product == DEPTH else value == expected
        passed &= ok
        trials.append([position, expected, raw, value, ok])
    available = (
        {"depth": ["um", 29000, 34000]}
        if device.product == DEPTH
        else {"height": ["mm", 205, 205]}
    )
    return bool(passed), available, dict(mounted=mounted, trials=trials)
