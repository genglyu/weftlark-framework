"""Trusted, synchronous Residual 1 side records for sim.native.Run.

An adapter using this observer chooses to predict every ordinary write.
Nothing here holds a platform handle. Serialization and archiving belong
outside real-time callbacks on a deployed platform.
"""

from ..lock import canonical, digest, parse, require


class Monitor:
    """One immutable, unconsumed prediction for one simulation binding.

    Pass this object as the Run audit callback. Register in the policy before
    returning an Action. Compare on a later observation before another action.
    A terminal event invalidates the pending comparison without grading it.
    """

    def __init__(self, archive, audit):
        self.archive = archive
        self.audit = audit
        self.pin = self.owner = None
        self._current = self._write = self._proposed = None
        self._last = -1
        self._closed = False
        self._waiting = False

    @property
    def current(self):
        return self._current

    def _emit(self, op, now, **fields):
        self.audit(dict(pin=self.pin, now=now, op=op, **fields))

    def _time(self, now):
        require(type(now) is int and 0 <= now < 2**63 and now >= self._last, "monitor_clock")
        self._last = now

    def __call__(self, event):
        op, now = event["op"], event["now"]
        self._time(now)
        if op == "delegate":
            require(self.pin is None, "already_bound")
            self.pin = event["pin"]
            self.owner = {k: event[k] for k in ("pin", "task", "generation")}
        require(self.pin is not None and event["pin"] == self.pin, "wrong_binding")
        if op == "resume":
            require(self._waiting and not self._closed, "unexpected_resume")
            self._waiting = False
        elif op in ("propose", "commit"):
            require(self.current is not None and not self._closed, "missing_prediction")
            p = parse(self.archive.read(self.current))
            action = digest(canonical(event["values"]))
            require(
                self._write is None and event["seq"] == p["seq"] and action == p["action"],
                "wrong_write",
            )
            if op == "propose":
                require(self._proposed is None and now >= int(p["issued_ns"]), "wrong_proposal")
                self._proposed = event["seq"]
            else:
                require(
                    self._proposed == event["seq"]
                    and str(now) == p["at_ns"]
                    and str(event["ends_ns"]) == p["ends_ns"],
                    "wrong_write",
                )
                self._write = self.owner | dict(
                    prediction=self.current,
                    seq=event["seq"],
                    action=action,
                    at_ns=str(now),
                    ends_ns=str(event["ends_ns"]),
                    ack_ns=None,
                )
        elif op == "ack":
            require(
                self._write is not None
                and self._write["seq"] == event["seq"]
                and self._write["ack_ns"] is None,
                "wrong_ack",
            )
            self._write["ack_ns"] = str(now)
        elif op in ("ask", "veto", "deadline", "finish", "exit"):
            if op == "ask":
                self._waiting = True
            else:
                self._closed = True
            if self.current is not None:
                self._emit("discard_prediction", now, prediction=self.current, reason=op)
                self._clear()
        self.audit(event)

    def _clear(self):
        self._current = self._write = self._proposed = None

    def register(self, prediction, now):
        from _weftlark import check_residual

        self._time(now)
        require(
            not self._closed
            and not self._waiting
            and self.owner is not None
            and self.current is None,
            "inactive_prediction",
        )
        require(
            all(prediction.get(k) == v for k, v in self.owner.items())
            and prediction.get("issued_ns") == str(now),
            "wrong_prediction",
        )
        raw = canonical(prediction)
        key = digest(raw)
        packet = dict(
            prediction=prediction, current=key, now_ns=str(now), write=None, frame=None
        )
        require(
            check_residual(canonical(packet)) == ("pending", "no_write"), "invalid_prediction"
        )
        self._current = self.archive.put(raw)
        self._emit("predict", now, prediction=key)
        return key

    def compare(self, key, frame, now):
        from _weftlark import check_residual

        self._time(now)
        require(
            key is not None and key == self.current and not self._closed, "obsolete_prediction"
        )
        packet = canonical(
            dict(
                prediction=parse(self.archive.read(key)),
                current=key,
                now_ns=str(now),
                write=self._write,
                frame=frame,
            )
        )
        state, reason = check_residual(packet)
        if state != "pending":
            self._clear()
        self._emit(
            "compare",
            now,
            prediction=key,
            packet=self.archive.put(packet),
            state=state,
            reason=reason,
        )
        return state, reason
