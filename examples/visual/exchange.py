"""Single-use, frame-bound numeric proposals for the paused arm example."""

from weftlark.lock import canonical, digest, parse, require

from .arm import BOUNDS, INCREMENT, PERIOD

MAX_REPLY = 1024


def expose(pin, index, commanded, png):
    description = dict(
        pin=pin,
        step=index,
        time_ns=index * PERIOD,
        rgb=digest(png),
        commanded_mrad=list(commanded),
        limits_mrad=[list(p) for p in BOUNDS],
        max_delta_mrad=INCREMENT,
    )
    return description | {"frame": digest(canonical(description))}


def resolve(raw, frame, commanded, *, elapsed_ns, timeout_ns):
    """The host supplies the expected binding and the previous committed target."""
    require(
        raw is not None and type(elapsed_ns) is int and 0 <= elapsed_ns < timeout_ns,
        "no_reply",
    )
    require(isinstance(raw, bytes) and 0 < len(raw) <= MAX_REPLY, "invalid_reply")
    try:
        decision = parse(raw)
    except (ValueError, RecursionError):
        raise ValueError("invalid_reply") from None
    require(
        isinstance(decision, dict) and decision.keys() == {"frame", "delta_mrad", "finish"},
        "invalid_reply",
    )
    require(decision["frame"] == frame, "wrong_frame")
    delta = decision["delta_mrad"]
    require(type(decision["finish"]) is bool, "invalid_reply")
    require(delta is not None, "observe_again")
    require(
        isinstance(delta, list)
        and len(delta) == len(commanded)
        and all(type(x) is int and abs(x) <= INCREMENT for x in delta),
        "invalid_delta",
    )
    target = tuple(x + d for x, d in zip(commanded, delta, strict=True))
    require(all(lo <= x <= hi for x, (lo, hi) in zip(target, BOUNDS, strict=True)), "range")
    return target, decision["finish"]
