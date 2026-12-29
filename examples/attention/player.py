"""A local player. Its only environmental inputs are fresh RGB and its command history."""

from examples.visual import arm, exchange
from weftlark.lock import canonical, digest, parse, require
from weftlark.sim.native import Action, Attention

from . import feedback as fb
from . import memory


class Player:
    def __init__(
        self, mode, initial, monitor, source, models, learned=None, *, probe_allowed=False
    ):
        require(mode in ("visual", "probe", "ask", "analytic"), "unknown_mode")
        require(learned is None or mode == "ask", "wrong_memory")
        self.candidate = parse(learned) if learned is not None else None
        self.memory_id = digest(learned) if learned is not None else None
        self.mode = mode
        self.probe_allowed = probe_allowed is True
        self.sign = 1
        self.commanded = initial
        self.seq = 0
        self.monitor = monitor
        self.source = source
        self.models = models
        self.motion = None
        self.last = None
        self.points = self.png = self.view = self.basis = None
        self.admitted = None
        self.recheck = None
        self.reason = None
        self.probing = False

    def observe(self, now, png):
        if png is None:
            self.points = self.png = self.view = self.basis = None
            self.monitor.audit(dict(op="lost_camera", pin=self.monitor.pin, now=now))
            return
        self.png = png
        self.points = fb.pose(png)
        self.view = exchange.expose(self.monitor.pin, now // arm.PERIOD, self.commanded, png)
        store = self.monitor.archive
        require(store.put(png) == self.view["rgb"], "changed_image")
        self.basis = store.put(canonical(self.view))
        self.monitor.audit(dict(op="camera", pin=self.monitor.pin, now=now, basis=self.basis))

    def compare(self, now):
        if self.monitor.current is None:
            return None
        if self.view is None:
            # A missing frame is not a fresh, low-quality measurement.
            return self.monitor.compare(self.monitor.current, None, now)
        require(self.view["time_ns"] == now, "stale_image")
        snapshot = fb.measurement(
            self.monitor.owner, self.seq, self.source, self.points, now, self.basis
        )
        state, reason = self.monitor.compare(self.monitor.current, snapshot, now)
        require(state != "pending", "expected_final_comparison")
        before, delta, sign = self.last
        self.motion = fb.Motion(before, self.points, delta, sign)
        return state, reason

    def decide(self, now):
        def ask(reason):
            self.reason = reason
            return Attention(reason, now + fb.HELP_TICKS * arm.PERIOD)

        def local_event(op, sign):
            self.monitor.audit(
                dict(op=op, pin=self.monitor.pin, now=now, memory=self.memory_id, sign=sign)
            )

        verdict = self.compare(now)
        if self.view is None or self.view["time_ns"] != now:
            return ask("no_image")
        if self.points is None:
            return ask("unresolved_markers")
        pulse = self.mode == "probe" and self.seq == 0
        if self.admitted is not None:
            hint, self.admitted = self.admitted, None
            if not self.acceptable(hint):
                return ask("changed_after_review")
            if hint == "probe":
                pulse = self.probing = True
                local_event("retest", self.sign)
            else:
                self.sign = fb.SIGNS[hint]
        elif self.probing:
            self.probing = False
            if verdict is None or verdict[0] != "consistent":
                return ask("failed_retest")
        elif self.recheck is not None:
            corrected, first = self.recheck
            self.recheck = None
            if self.candidate["check"] == "turn":
                # The residual is for the diagnostic write alone. Separately
                # check geometry against the initial view and both increments.
                net = tuple(x + y for x, y in zip(first.delta, self.motion.delta, strict=True))
                self.motion = fb.Motion(first.before, self.points, net, first.assumed)
                if verdict is None or verdict[0] != "consistent":
                    return ask("unstable_support")
            if not self.motion.supports(corrected, self.points):
                return ask("unstable_support")
            self.sign = corrected
            local_event("recall", corrected)
        elif self.mode == "probe" and self.seq == 1:
            candidate = fb.SIGNS.get(fb.diagnose(self.motion))
            if not self.motion.supports(candidate, self.points):
                return ask("ambiguous_probe")
            self.sign = candidate
        elif self.mode != "visual" and verdict is not None and verdict[0] != "consistent":
            if verdict[0] != "contradicted":
                return ask("uncertain_motion")
            if self.mode == "analytic" and self.seq == 1:
                corrected = fb.SIGNS.get(fb.diagnose(self.motion))
                if corrected == self.sign or not self.motion.supports(corrected, self.points):
                    return ask("motion_conflict")
            else:
                corrected = (
                    memory.recall(self.candidate, self.motion) if self.seq == 1 else None
                )
            if corrected is None:
                return ask("motion_conflict")
            if self.candidate is not None and self.candidate["check"] == "hold":
                self.recheck = corrected, self.motion
                local_event("consider", corrected)
                return None
            if self.candidate is not None and self.candidate["check"] == "turn":
                test = fb.choose_test(self.points, self.commanded, self.view["limits_mrad"][0])
                if not self.probe_allowed or test is None:
                    return ask("motion_conflict")
                delta, gap = test
                self.recheck = corrected, self.motion
                self.monitor.audit(
                    dict(
                        op="test_direction",
                        pin=self.monitor.pin,
                        now=now,
                        sign=corrected,
                        delta_mrad=delta,
                        gap_mpx=gap,
                        memory=self.memory_id,
                    )
                )
                target = (self.commanded[0] + delta, self.commanded[1])
                return self.issue(now, target, corrected)
            self.sign = corrected
            local_event("infer" if self.candidate is None else "recall", corrected)
        if pulse:
            if not self.probe_allowed:
                return ask("probe_denied")
            if self.seq == 0:
                local_event("initial_probe", self.sign)
            target = (self.commanded[0] + fb.PULSE_MRAD, self.commanded[1])
            if target[0] > self.view["limits_mrad"][0][1]:
                return ask("probe_limit")
        else:
            target = fb.visual_action(self.view, self.png, self.sign)
        if target is None:
            return ask("no_candidate")
        return self.issue(now, target, self.sign)

    def issue(self, now, target, forecast_sign):
        prediction = fb.expectation(
            self.monitor.owner,
            self.seq + 1,
            forecast_sign,
            self.models,
            self.basis,
            self.source,
            self.commanded,
            target,
            self.points,
            now,
        )
        self.monitor.register(prediction, now)
        delta = tuple(q - p for p, q in zip(self.commanded, target, strict=True))
        self.last = self.points, delta, forecast_sign
        return Action(tuple(q * 1000 for q in target), now + 2 * arm.PERIOD)

    def applied(self, values, seq):
        require(seq == self.seq + 1 and all(v % 1000 == 0 for v in values), "bad_write")
        self.commanded = tuple(v // 1000 for v in values)
        self.seq = seq

    def acceptable(self, hint):
        if self.motion is None:
            return False
        if hint == "probe":
            return (
                self.probe_allowed
                and self.reason == "unstable_support"
                and self.motion.fits(self.sign, self.points)
            )
        sign = fb.SIGNS.get(hint)
        return (
            self.reason == "motion_conflict"
            and sign != self.motion.assumed
            and self.motion.rotation_mrad() is not None
            and self.motion.supports(sign, self.points)
        )

    def review(self, now, hint):
        # The requested sign is only staged. It is first used on a later
        # running callback, after the Rust gate has accepted Resume.
        if self.view is None or self.view["time_ns"] != now or not self.acceptable(hint):
            return False
        self.admitted = hint
        return True
