"""Independent Transition 1 checker. It has no actuator or delegation authority."""

import json
import re
import sys

from .lock import DIGEST, TOKEN, Refusal, canonical, digest, parse, require

_INVALID = "invalid_transition"
_NS = re.compile("0|[1-9][0-9]{0,18}")
_PHASES = ("idle", "running", "waiting", "review", "retiring", "closed")
_NAMES = "run resource clock task goal consult source target"
_TIMES = (
    "opened_ns until_ns limit_ns deadline_ns tick_ns ttl_ns review_ns transfer_ns recovery_ns"
)
_TESTS = "recovery maintain entry path release"


def _fields(o, keys):
    require(isinstance(o, dict) and o.keys() == set(keys.split()), _INVALID)


def _text(pattern, value):
    require(isinstance(value, str) and pattern.fullmatch(value), _INVALID)


def _time(n):
    _text(_NS, n)
    require(int(n) < 2**63, _INVALID)
    return int(n)


def _positive(n):
    require(type(n) is int and 0 < n < 2**32, _INVALID)


def _intent(i):
    _fields(i, f"transition pin contract generation {_NAMES} {_TIMES}")
    require(i["transition"] == "1", _INVALID)
    for key in _NAMES.split():
        _text(TOKEN, i[key])
    _text(DIGEST, i["pin"])
    _text(DIGEST, i["contract"])
    _positive(i["generation"])
    return tuple(_time(i[key]) for key in _TIMES.split())


def _inspection(item):
    _fields(item, "now_ns phase current reply frame")
    _time(item["now_ns"])
    require(item["phase"] in _PHASES, _INVALID)
    if item["current"] is not None:
        _text(DIGEST, item["current"])
    reply, frame = item["reply"], item["frame"]
    if reply is not None:
        _fields(reply, "intent arrived_ns recommend")
        _text(DIGEST, reply["intent"])
        _time(reply["arrived_ns"])
        require(type(reply["recommend"]) is bool, _INVALID)
    if frame is not None:
        _fields(frame, f"sample sampled_ns error_ns clear evidence {_TESTS}")
        _positive(frame["sample"])
        _time(frame["sampled_ns"])
        _time(frame["error_ns"])
        require(type(frame["clear"]) is bool, _INVALID)
        _text(DIGEST, frame["evidence"])
        for key in _TESTS.split():
            require(frame[key] in ("pass", "fail", "unknown"), _INVALID)


def _dispatch(write):
    _fields(write, "seq starts_ns ends_ns")
    _positive(write["seq"])
    _time(write["starts_ns"])
    _time(write["ends_ns"])


class Consult:
    """One frozen question, valid until replacement, revocation or a terminal result."""

    def __init__(self, intent):
        (
            self.start,
            self.until,
            self.limit,
            self.deadline,
            self.tick,
            self.ttl,
            self.review,
            self.transfer,
            self.recovery,
        ) = _intent(intent)
        require(
            intent["source"] != intent["target"]
            and self.start < self.until <= self.limit <= self.deadline
            and 0 < self.tick < self.ttl
            and self.tick <= min(self.review, self.transfer),
            "invalid_window",
        )
        self.id = digest(canonical(intent))
        self.previous = self.start
        self.arrival = None
        self.sample = 0
        self.sampled = -1
        self.closed = False
        self.takeover_by = None
        self.seq = self.last_end = 0

    def inspect(self, item, write=None):
        """Consume local, ordered facts once. A bad history closes the consultation."""
        require(not self.closed, "closed_transition")
        self.closed = True
        _inspection(item)
        if write is None:
            require(self.takeover_by is None, "closed_transition")
        else:
            _dispatch(write)
            require(
                self.takeover_by is not None
                and write["seq"] > self.seq
                and int(write["starts_ns"]) == self.previous
                and int(write["ends_ns"]) == self.previous + self.tick,
                "invalid_dispatch",
            )
            self.seq = write["seq"]
            self.last_end = int(write["ends_ns"])
        state, reason = self._evaluate(item)
        if state in ("keep", "offer", "advance"):
            self.previous = int(item["now_ns"])
            self.closed = False
            if state == "offer":
                self.takeover_by = self.previous + self.transfer
        return dict(state=state, reason=reason)

    def _evaluate(self, item):
        now, current = int(item["now_ns"]), item["current"]
        require(now >= self.previous, "clock_regression")
        require(current is None or current == self.id, "obsolete_consult")
        if current is None or item["phase"] != "running" or now >= self.deadline:
            return "inactive", "authority"

        reply, frame = item["reply"], item["frame"]
        if reply is not None:
            require(reply["intent"] == self.id, "wrong_consult")
            require(self.arrival is None, "duplicate_reply")
            self.arrival = int(reply["arrived_ns"])
            require(self.previous <= self.arrival <= now, "invalid_arrival")
        if frame is not None:
            t, e = int(frame["sampled_ns"]), int(frame["error_ns"])
            lo = t - e
            require(self.start <= lo and t + e <= now, "invalid_timeline")
            require(self.sample < frame["sample"] and self.sampled < t, "sample_order")
            self.sample, self.sampled = frame["sample"], t

        end = self.limit - self.recovery
        if now > self.previous + self.review:
            return "protect", "monitor_gap"
        if now > end:
            return "protect", "reserve_lost"
        if self.takeover_by is not None and now > self.takeover_by:
            return "protect", "transfer_timeout"
        if self.takeover_by is None and now >= self.until:
            return "protect", "expired"
        if reply is not None and not reply["recommend"]:
            return "protect", "declined"
        if frame is None:
            return "protect", "missing"
        if lo + self.ttl <= now + self.tick:
            return "protect", "stale"
        if not frame["clear"]:
            return "protect", "blocked"
        if frame["recovery"] != "pass":
            return "protect", "no_recovery"
        if self.takeover_by is not None:
            if now < self.last_end:
                return "protect", "in_flight"
            if frame["path"] != "pass":
                return "protect", "path_lost"
            if lo < self.last_end:
                wait = "await_effect"
            elif frame["entry"] != "pass":
                wait = "await_entry"
            elif frame["release"] != "pass":
                wait = "await_release"
            else:
                return "admit", "observed"
            if frame["maintain"] != "pass":
                return "protect", "cannot_maintain"
            if now + self.review > self.takeover_by:
                return "protect", "transfer_timeout"
            return "advance", wait
        if now + self.transfer > end or now + self.transfer >= self.deadline:
            return "protect", "transfer_late"

        if self.arrival is None:
            reason = "pending"
        elif self.arrival >= lo:
            reason = "reobserve"
        else:
            for reason in ("entry", "path", "release"):
                if frame[reason] != "pass":
                    break
            else:
                return "offer", None
        if frame["maintain"] != "pass":
            return "protect", "cannot_maintain"
        if now + self.review > min(self.until, end, self.deadline - 1):
            return "protect", "last_review"
        return "keep", reason


def check(data):
    """Check a complete JSON trace. An invalid suffix invalidates the trace."""
    try:
        packet = parse(data)
    except (ValueError, RecursionError):
        return dict(error=_INVALID, decisions=None)
    try:
        require(isinstance(packet, dict), _INVALID)
        steps = []
        if "transfer" in packet:
            _fields(packet, "intent checks transfer")
            steps = packet["transfer"]
            require(isinstance(steps, list) and steps, _INVALID)
            for step in steps:
                _fields(step, "write check")
                _dispatch(step["write"])
                _inspection(step["check"])
        else:
            _fields(packet, "intent checks")
        items = packet["checks"]
        require(isinstance(items, list) and items, _INVALID)
        for item in items:
            _inspection(item)
        query = Consult(packet["intent"])
        decisions = [query.inspect(item) for item in items]
        decisions.extend(query.inspect(step["check"], step["write"]) for step in steps)
        return dict(error=None, decisions=decisions)
    except Refusal as exc:
        return dict(error=str(exc), decisions=None)


if __name__ == "__main__":
    for line in sys.stdin.buffer:
        print(json.dumps(check(line)), flush=True)
