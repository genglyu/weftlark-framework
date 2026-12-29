"""Independent Residual 1 checks. A verdict cannot grant control or grade a task."""

import json
import re
import sys

from .lock import DIGEST, TOKEN, Refusal, canonical, digest, parse, require

INVALID = "invalid_residual"
_NS = re.compile(r"0|[1-9][0-9]{0,18}")
_OWNER = ("pin", "task", "generation")
_SOURCE = ("clock", "stream", "calibration")


def _fields(obj, fields):
    require(isinstance(obj, dict) and obj.keys() == set(fields.split()), INVALID)


def _matches(v, pattern):
    require(isinstance(v, str) and pattern.fullmatch(v), INVALID)


def _ns(v):
    _matches(v, _NS)
    require(int(v) < 2**63, INVALID)
    return int(v)


def _owner(v, seq):
    _matches(v["pin"], DIGEST)
    _matches(v["task"], TOKEN)
    for k in ("generation", seq):
        require(type(v[k]) is int and 0 < v[k] < 2**32, INVALID)


def _source(v):
    _matches(v["clock"], TOKEN)
    _matches(v["stream"], TOKEN)
    _matches(v["calibration"], DIGEST)


def _bands(v):
    require(isinstance(v, list), INVALID)
    for b in v:
        _fields(b, "name unit low high")
        _matches(b["name"], TOKEN)
        _matches(b["unit"], TOKEN)
        for key in ("low", "high"):
            require(type(b[key]) is int and -(2**31) <= b[key] < 2**31, INVALID)


def _input(packet):
    _fields(packet, "prediction current write frame now_ns")
    if packet["current"] is not None:
        _matches(packet["current"], DIGEST)
    now = _ns(packet["now_ns"])
    p, w, f = packet["prediction"], packet["write"], packet["frame"]
    _fields(
        p,
        "residual pin task generation seq model basis action clock stream calibration "
        "issued_ns at_ns ends_ns from_ns through_ns until_ns bands",
    )
    require(p["residual"] == "1", INVALID)
    _owner(p, "seq")
    _source(p)
    for k in ("action", "model", "basis"):
        _matches(p[k], DIGEST)
    times = [
        _ns(p[k])
        for k in ("issued_ns", "at_ns", "ends_ns", "from_ns", "through_ns", "until_ns")
    ]
    tables = [p["bands"]]
    if w is not None:
        _fields(w, "prediction pin task generation seq action at_ns ends_ns ack_ns")
        _owner(w, "seq")
        for k in ("prediction", "action"):
            _matches(w[k], DIGEST)
        for k in ("at_ns", "ends_ns", "ack_ns"):
            if k != "ack_ns" or w[k] is not None:
                _ns(w[k])
    if f is not None:
        _fields(
            f,
            "pin task generation after_seq stream clock calibration evidence "
            "sampled_ns error_ns ready_ns quality bands",
        )
        _owner(f, "after_seq")
        _source(f)
        _matches(f["evidence"], DIGEST)
        for k in ("sampled_ns", "error_ns", "ready_ns"):
            _ns(f[k])
        require(
            f["quality"] in ("pass", "fail", "unknown")
            and (f["quality"] == "pass") == (f["bands"] is not None),
            INVALID,
        )
        if f["bands"] is not None:
            tables.append(f["bands"])
    for values in tables:
        _bands(values)
    for values in tables:
        require(
            values
            and len({b["name"] for b in values}) == len(values)
            and all(b["low"] <= b["high"] for b in values),
            "invalid_bands",
        )
    return p, w, f, now, times


def _status(packet):
    p, w, f, now, (issued, at, end, start, last, until) = _input(packet)
    key = digest(canonical(p))
    require(packet["current"] == key, "obsolete_prediction")
    require(issued <= at < end <= start <= last < until and issued <= now, "invalid_window")
    if w is not None:
        require(
            w["prediction"] == key
            and all(w[k] == p[k] for k in (*_OWNER, "seq", "action", "at_ns", "ends_ns")),
            "wrong_write",
        )
    if f is not None:
        require(
            w is not None
            and f["after_seq"] == p["seq"]
            and all(f[k] == p[k] for k in (*_OWNER, *_SOURCE)),
            "wrong_frame",
        )
        if f["bands"] is not None:

            def order(values):
                return [(b["name"], b["unit"]) for b in values]

            require(order(f["bands"]) == order(p["bands"]), "wrong_channels")
    if w is not None:
        require(
            at <= now and (w["ack_ns"] is None or at <= int(w["ack_ns"]) <= now),
            "invalid_timeline",
        )
    if f is not None:
        t, r = int(f["sampled_ns"]), int(f["error_ns"])
        require(0 <= t - r <= t + r <= int(f["ready_ns"]) <= now, "invalid_timeline")
    waiting = "pending" if now < until else "inconclusive"
    if w is None:
        return waiting, "no_write"
    if w["ack_ns"] is None:
        return waiting, "unconfirmed"
    if f is None:
        return waiting, "missing"
    if now >= until:
        return "inconclusive", "late"
    if not start <= t - r <= t + r <= last:
        return "inconclusive", "timing"
    if f["quality"] != "pass":
        return "inconclusive", "quality"
    ambiguous = False
    for predicted, measured in zip(p["bands"], f["bands"], strict=True):
        if max(predicted["low"], measured["low"]) > min(predicted["high"], measured["high"]):
            return "contradicted", None
        ambiguous |= measured["low"] < predicted["low"] or measured["high"] > predicted["high"]
    if ambiguous:
        return "inconclusive", "overlap"
    return "consistent", None


def check(data):
    """Check an untrusted JSON line against its supplied host facts."""
    try:
        packet = parse(data)
    except (ValueError, RecursionError):
        code = INVALID
    else:
        try:
            state, reason = _status(packet)
            return dict(error=None, state=state, reason=reason)
        except Refusal as exc:
            code = str(exc)
    return dict(error=code, state=None, reason=None)


if __name__ == "__main__":
    for line in sys.stdin.buffer:
        print(json.dumps(check(line)), flush=True)
