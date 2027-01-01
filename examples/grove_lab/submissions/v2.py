"""One- or two-cell delivery in the first uninterrupted free handoff window."""

_LANES = "ABC"


def _finish(lane, cells):
    if not isinstance(lane, dict):
        return None
    t = lane.get("distance")
    slots = lane.get("reserved")
    # Bound the size of all three JSON integers, even on malformed input.
    if type(t) is not int or not 1 <= t < 10**600 or not isinstance(slots, list):
        return None

    # Tick 1 is index 0. Earlier reservations cannot delay this box.
    # Cap the relevant scan to keep the per-call instruction budget bounded.
    start = t - 1
    stop = min(len(slots), start + 256)
    run = 0
    for i in range(start, stop):
        bit = slots[i]
        if type(bit) is not int or bit not in (0, 1):
            return None
        run = 0 if bit else run + 1
        if run == cells:
            return i + 1
    if stop < len(slots):
        return None
    # The schedule ends in an unlimited free tail. Keep any free prefix.
    return max(t, len(slots) + 1) + cells - run - 1


def summarize(observation):
    if not isinstance(observation, dict):
        return {"hold": "observation"}
    if observation.get("source") != "sorter" or observation.get("clock") != "line_tick":
        return {"hold": "origin"}
    for field, expected in (("sampled", -2), ("arrived", -1), ("ready", 0), ("now", 0)):
        value = observation.get(field)
        if type(value) is not int or value != expected:
            return {"hold": "timing"}

    cargo = observation.get("cargo")
    cells = cargo.get("cells") if isinstance(cargo, dict) else None
    if type(cells) is not int or cells not in (1, 2):
        return {"hold": "cells"}
    lanes = observation.get("lanes")
    if not isinstance(lanes, dict):
        return {"hold": "lanes"}

    finishes = {}
    for name in _LANES:
        t = _finish(lanes.get(name), cells)
        if t is None:
            return {"hold": name}
        finishes[name] = t
    return finishes


def decide(state):
    if "hold" in state:
        return {"action": None, "doubt": True}
    return {"action": min(_LANES, key=state.get), "doubt": False}


def review(state, feedback):
    if "hold" in state or not isinstance(feedback, dict):
        return True
    name = feedback.get("action")
    accepted = feedback.get("accepted")
    delivered = feedback.get("delivered")
    return not (
        isinstance(name, str)
        and name in state
        and type(accepted) is int
        and accepted == 0
        and type(delivered) is int
        and delivered == state[name]
    )
