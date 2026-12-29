"""Independent Sampling 1 record checks and a per-delegation audit log.

Neither interface can authorize actions. The receiver owns active IDs, the
execution clock, calibration and the evidence behind every measurement.
"""

import json
import re
import sys

from .lock import DIGEST, TOKEN, Refusal, canonical, digest, parse, require, verify

_NS = re.compile("0|[1-9][0-9]{0,18}")
_INVALID = "invalid_sampling"
_GRADES = ("pass", "fail", "unknown")


def _text(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _fields(obj, names):
    require(isinstance(obj, dict) and obj.keys() == set(names.split()), _INVALID)


def _ns(n):
    require(_text(_NS, n) and int(n) < 2**63, _INVALID)
    return int(n)


def _positive(n):
    return type(n) is int and 0 < n < 2**32


def _inputs(packet):
    _fields(packet, "intent current frame now_ns used")
    i, f = packet["intent"], packet["frame"]
    require(packet["current"] is None or _text(DIGEST, packet["current"]), _INVALID)
    require(type(packet["used"]) is bool, _INVALID)
    _fields(
        i,
        "sampling pin run task generation opportunity stream clock calibration "
        "opened_ns decide_by_ns effect_by_ns response_ns ttl_ns request reason help estimate",
    )
    require(i["sampling"] == "1" and type(i["request"]) is bool, _INVALID)
    require(
        _positive(i["generation"]) and (i["help"] is None or _positive(i["help"])), _INVALID
    )
    require(all(_text(DIGEST, i[k]) for k in ("pin", "calibration")), _INVALID)
    require(
        all(
            _text(TOKEN, i[k])
            for k in ("run", "task", "opportunity", "stream", "clock", "reason")
        ),
        _INVALID,
    )
    e = i["estimate"]
    _fields(e, "quality arrival useful risks")
    require(all(e[k] in _GRADES for k in ("quality", "arrival", "useful")), _INVALID)
    require(e["risks"] is None or _text(DIGEST, e["risks"]), _INVALID)
    if f is not None:
        _fields(
            f,
            "intent id stream clock calibration sampled_ns error_ns arrived_ns ready_ns quality evidence",
        )
        require(
            all(_text(DIGEST, f[k]) for k in ("intent", "calibration", "evidence")), _INVALID
        )
        require(all(_text(TOKEN, f[k]) for k in ("id", "stream", "clock")), _INVALID)
        require(f["quality"] in _GRADES, _INVALID)
        for k in ("sampled_ns", "error_ns", "arrived_ns", "ready_ns"):
            if f[k] is not None or k in ("sampled_ns", "error_ns"):
                _ns(f[k])
    times = [
        _ns(i[k])
        for k in ("opened_ns", "decide_by_ns", "effect_by_ns", "response_ns", "ttl_ns")
    ]
    return i, f, _ns(packet["now_ns"]), times


def _status(packet):
    i, f, now, (start, decide, effect, response, ttl) = _inputs(packet)
    key = digest(canonical(i))
    require(packet["current"] == key, "obsolete_intent")
    require(start <= decide <= effect and now >= start and ttl > 0, "invalid_window")
    if not i["request"]:
        require(f is None, "unexpected_frame")
        return "skipped", None
    if f is not None:
        require(f["intent"] == key, "wrong_intent")
        require(all(i[k] == f[k] for k in ("clock", "stream", "calibration")), "wrong_source")
        t, err = int(f["sampled_ns"]), int(f["error_ns"])
        lower = t - err
        last = t + err
        require(start <= lower and last <= now, "invalid_timeline")
        for k in ("arrived_ns", "ready_ns"):
            if f[k] is None:
                require(f["ready_ns"] is None and f["quality"] == "unknown", "invalid_timeline")
                break
            require(last <= int(f[k]) <= now, "invalid_timeline")
            last = int(f[k])
    if now > decide:
        return "fallback", "decision_late"
    if response > effect - now:
        return "fallback", "effect_late"
    if f is not None and now - lower >= ttl:
        return "fallback", "stale"
    if f is None or f["ready_ns"] is None:
        if now < min(decide, effect - response):
            return "pending", None
        return "fallback", "missing" if f is None else "not_ready"
    if f["quality"] != "pass":
        return "fallback", "quality"
    return "available", None


def _check(packet):
    state, reason = _status(packet)
    if packet["used"]:
        require(state == "available", "ineligible_use")
        state = "used"
    return dict(state=state, reason=reason, error=None)


def check(data):
    """Check one JSON record, without access to the platform."""
    try:
        packet = parse(data)
    except (ValueError, RecursionError):
        code = _INVALID
    else:
        try:
            return _check(packet)
        except Refusal as exc:
            code = str(exc)
    return dict(error=code, state=None, reason=None)


class SamplingLog:
    """Audit ordered snapshots from one trusted Lock 1 installation and delegation.

    Feed all streams for this delegation to one log, in receiver order. An
    independent reporter supplies the current ID and actual use. This is
    for audit, never a source of authorization or a substitute for the clock.
    """

    def __init__(self, inspection, *, task, generation):
        verify(**inspection)
        binding = inspection["binding"]
        self._scope = dict(
            pin=inspection["pin"],
            run=binding["run"],
            task=task,
            generation=generation,
            calibration=binding["artifacts"]["calibration"],
            clock=binding["configure"]["clock"],
        )
        require(_positive(generation) and _text(TOKEN, task), _INVALID)
        self._last = {}
        self._frames = {}
        self._now = 0

    def append(self, data):
        packet = parse(data)
        result = _check(packet)
        i, f, now = packet["intent"], packet["frame"], int(packet["now_ns"])
        require(all(i[k] == v for k, v in self._scope.items()), "wrong_binding")
        require(now >= self._now, "clock_regression")
        key = i["opportunity"]
        if key in self._last:
            prior, state = self._last[key]
            require(state in ("pending", "available"), "closed_opportunity")
            require(prior["current"] == packet["current"], "changed_intent")
            prev = prior["frame"]
            if prev is not None:
                require(f is not None, "changed_frame")
                for k, value in prev.items():
                    if k == "quality" and prev["ready_ns"] is None:
                        continue
                    if value is not None:
                        require(value == f[k], "changed_frame")
            for k in ("arrived_ns", "ready_ns"):
                if f and f[k] is not None and (not prev or prev[k] is None):
                    require(int(f[k]) >= int(prior["now_ns"]), "backdated_delivery")
        if f is not None:
            identity = i["stream"], f["id"]
            require(self._frames.get(identity, key) == key, "reused_frame")
            self._frames[identity] = key
        self._last[key] = packet, result["state"]
        self._now = now
        return result

    def counts(self):
        """Count each opportunity and image once, even across repeated polls."""
        items = list(self._last.values())
        intents = [p["intent"] for p, _ in items]
        frames = [p["frame"] for p, _ in items if p["frame"] is not None]
        return dict(
            opportunities=len(items),
            requested=sum(i["request"] for i in intents),
            help_links=len({i["help"] for i in intents if i["help"] is not None}),
            exposures=len(self._frames),
            arrivals=sum(f["arrived_ns"] is not None for f in frames),
            ready=sum(f["ready_ns"] is not None for f in frames),
            **{
                k: sum(s == k for _, s in items)
                for k in ("skipped", "pending", "available", "fallback", "used")
            },
        )


if __name__ == "__main__":
    for line in sys.stdin.buffer:
        print(json.dumps(check(line)), flush=True)
