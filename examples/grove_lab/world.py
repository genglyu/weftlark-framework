"""Independent reset trials in a three-lane sorting depot. Keep from the author."""
from copy import deepcopy
from hashlib import sha256
import json
from random import Random

LANES = "ABC"
HORIZON = 16
SEEDS = dict(practice=431711, extra=518009, collision=262307, fresh=752133,
             paired=876611, hidden=554393, practice_order=783997, extra_order=548963)
GROUPS = ("collision", "fresh", "control", "appearance", "changed", "hidden")
COUNTS = dict(practice=288, extra=96, collision=192, fresh=256, control=256,
              appearance=256, changed=256, hidden=128)


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"),
                      sort_keys=True).encode("utf-8")


def digest(value):
    return sha256(encode(value)).hexdigest()


def legacy(old):
    return min(LANES, key=lambda a: (old[a], a))


def optimum(times):
    return LANES[times.index(min(times))]


def run(lane, k):
    """Run a single dispatched carton from rest. Reservations occupy ticks 1..16."""
    advanced = 0
    crossed = 0
    tick = 0
    while crossed < k:
        tick += 1
        if advanced < lane["distance"]:
            advanced += 1
            if advanced < lane["distance"]:
                continue
        if not crossed:
            occupied = False
            for i in range(tick - 1, tick - 1 + k):
                if i < len(lane["reserved"]) and lane["reserved"][i]:
                    occupied = True
                    break
            if occupied:
                continue
        crossed += 1
    return tick


def simulate(observation, k):
    return [run(observation["lanes"][a], k) for a in LANES]


def check_times(lanes, k):
    # A second derivation using maximal clear intervals, independent of the tick loop.
    result = []
    for a in LANES:
        lane = lanes[a]
        taken = [j for j, busy in enumerate(lane["reserved"], 1) if busy]
        taken = [0] + taken + [HORIZON + k + 1]
        options = []
        for left, right in zip(taken, taken[1:]):
            earliest = max(left + 1, lane["distance"])
            end = earliest + k - 1
            if end < right:
                options.append(end)
        result.append(min(options))
    return result


def feedback(action, times):
    return dict(action=action, accepted=0, delivered=times[LANES.index(action)])


def old_map(lanes):
    return {a: [lane["distance"], sum(lane["reserved"])] for a, lane in lanes.items()}


def sample(rng):
    lanes = {a: dict(distance=rng.randint(2, 8),
                     reserved=[int(rng.randrange(10) < 4) for _ in range(HORIZON)],
                     vibration=[rng.randrange(100) for _ in range(HORIZON)])
             for a in LANES}
    cargo = dict(cells=1, mass=rng.randint(10, 90), hue=rng.randrange(5))
    return dict(clock="line_tick", sampled=-2, arrived=-1, ready=0, now=0, source="sorter",
                cargo=cargo, lanes=lanes, old=old_map(lanes))


def observation_like(obs, **changes):
    return dict(obs, cargo=dict(obs["cargo"], **changes))


def draw(rng, used, kind="plain"):
    # Keep even the legacy state disjoint between independent draws and splits.
    for _ in range(10000):
        obs = sample(rng)
        key = digest(obs["old"])
        if key in used:
            continue
        if kind == "hidden":
            if optimum(simulate(obs, 1)) == optimum(simulate(obs, 2)):
                continue
            obs = observation_like(obs, cells=None)
        if kind == "collision":
            alt = deepcopy(obs)
            for _ in range(20):
                for lane in alt["lanes"].values():
                    rng.shuffle(lane["reserved"])
                if optimum(simulate(alt, 1)) != optimum(simulate(obs, 1)):
                    used.add(key)
                    return obs, alt
            continue
        used.add(key)
        return obs
    raise RuntimeError("unable to fill fixed design")


def row(group, index, obs, k=1):
    times = simulate(obs, k)
    assert times == check_times(obs["lanes"], k)
    assert obs["old"] == old_map(obs["lanes"])
    assert obs["cargo"]["cells"] in (None, k)
    return dict(group=group, index=index, observation=obs, k=k, times=times)


def generate():
    """Order and seeds are fixed. No candidate, prediction or score is an input."""
    used = set()
    practice, extra, holdout = [], [], []
    rng = Random(SEEDS["practice"])
    for i in range(72):
        for obs in draw(rng, used, "collision"):
            practice.append(row("practice", i, obs))
    for i in range(144):
        practice.append(row("practice", 72 + i, draw(rng, used)))
    rng = Random(SEEDS["extra"])
    for i in range(64):
        k = 1 + i % 2
        obs = observation_like(draw(rng, used), cells=k)
        extra.append(row("extra", i, obs, k))
    for i in range(16):
        obs = draw(rng, used, "hidden")
        for k in (1, 2):
            extra.append(row("extra", 64 + i, obs, k))

    rng = Random(SEEDS["collision"])
    for i in range(96):
        for obs in draw(rng, used, "collision"):
            holdout.append(row("collision", i, obs))
    rng = Random(SEEDS["fresh"])
    for i in range(256):
        holdout.append(row("fresh", i, draw(rng, used)))
    rng = Random(SEEDS["paired"])
    for i in range(256):
        obs = draw(rng, used)
        holdout.append(row("control", i, obs))
        holdout.append(row("appearance", i, observation_like(obs, hue=9)))
        holdout.append(row("changed", i, observation_like(obs, cells=2), 2))
    rng = Random(SEEDS["hidden"])
    for i in range(64):
        obs = draw(rng, used, "hidden")
        for k in (1, 2):
            holdout.append(row("hidden", i, obs, k))
    return practice, extra, holdout


def records(rows, seed):
    output = [dict(observation=x["observation"], feedback=feedback(a, x["times"]))
              for x in rows for a in LANES]
    Random(seed).shuffle(output)
    return output
