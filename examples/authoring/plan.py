"""Prespecified practice, blind comparison and separate restart conditions."""

from weftlark.learning import identity
from weftlark.lock import canonical, parse

from . import bench, policy


def scene(load, x, y, fault="none"):
    return {"load": load, "goal": [x, y], "fault": fault}


PRACTICE = [scene(load, 12000, -9000) for load in (1000, 950, 1050)]
PAIRS = [
    scene(load, x, y)
    for load in (955, 970, 990, 1015, 1035, 1045)
    for x, y in ((-8100, 12500), (14400, -6400), (6200, 9900))
] + [
    scene(975, 10000, 10000, "unpowered"),
    scene(1025, -11000, 8500, "silence"),
]
RESTART = [scene(load, -13200, -9800) for load in (965, 1005, 1040)]
BUDGET = 12
MESSAGE_LIMIT = 512 * 1024


def group(sdk, condition):
    return identity(dict(sdk=sdk, condition=condition))


def domain(sdk):
    return canonical(
        dict(
            sdk=sdk,
            fixture="two.slides.1",
            masses_g=bench.MASSES_G[sdk],
            load=[950, 1050],
            max_goal_um=policy.TARGET_LIMIT,
            axes=bench.CHANNELS,
            period_ns=policy.TICK,
        )
    )


def assess(domain_bytes, measurement):
    expected, seen = parse(domain_bytes), parse(measurement)
    if not isinstance(seen, dict) or set(expected) != set(seen):
        return "unknown"
    load = seen["load"]
    if type(load) is not int:
        return "unknown"
    if not expected["load"][0] <= load <= expected["load"][1]:
        return "fail"
    return "pass" if canonical(expected | {"load": load}) == measurement else "fail"


def acceptable(row):
    if row["commands"] != row["receipts"]:
        return False
    expected = {
        "none": ("success", [], policy.STEPS),
        "unpowered": ("failure", ["unsettled"], policy.STEPS - policy.WINDOW + 1),
        "silence": ("unknown", ["no_state"], 4),
    }[row["scene"]["fault"]]
    return (row["result"], row["asks"], row["commands"]) == expected


def compare(before, after):
    if before["scene"] != after["scene"] or before["sdk"] != after["sdk"]:
        return "unknown"
    if after["scene"]["fault"] == "none" and after["result"] == "unknown":
        return "unknown"
    # Fault trials grade detection and containment, not completion of the motion.
    return "pass" if acceptable(after) else "fail"
