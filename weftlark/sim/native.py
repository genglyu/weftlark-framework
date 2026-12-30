"""In-process runtime for trusted synchronous simulation adapters only.

The simulator owns the clock. A callback receives no authority from its input
values. A successful setter is a receipt, never a completed task.
"""

import math
from dataclasses import dataclass

from weftlark.lock import canonical


class DeadlineExpired(ValueError):
    """The execution clock retired the grant before another step could start."""


@dataclass(frozen=True)
class Reading:
    values: tuple[int, ...]
    sampled_ns: int
    error_ns: int = 0
    clear: bool = True


@dataclass(frozen=True)
class Action:
    values: tuple[int, ...]
    expires_ns: int


@dataclass(frozen=True)
class Attention:
    reason: str
    until_ns: int


@dataclass(frozen=True)
class Assessment:
    sampled_ns: int
    exited: bool
    target: str
    constraints: str
    history: str
    error_ns: int = 0


class Run:
    """One binding, one fixed-step simulation starting at zero, one grant.

    Trusted host code owns this object. The skill sees only (now, reading).
    A silent sensor call yields None, never a new copy of an old observation.
    Implement barrier(reason) in the platform, including any hold needed
    during waits. A callback error permanently retires this run.
    """

    def __init__(
        self,
        archive,
        pin,
        artifacts,
        *,
        task,
        goal,
        generation,
        deadline_ns,
        lower,
        upper,
        sense,
        decide,
        apply,
        barrier,
        audit=None,
        review=None,
    ):
        from _weftlark import Simulation

        record = archive.claim_simulation(pin, artifacts)
        self._dependencies = getattr(archive, "check_dependencies", None)
        self._gate = Simulation(canonical(record), task, generation, goal)
        self.period_ns = int(record["binding"]["configure"]["tick_ns"])
        self.pin = self._gate.binding
        self.release = record["binding"]["release_id"]
        self.sense, self.decide, self.apply = sense, decide, apply
        self.barrier, self.audit = barrier, audit
        self.index = self.now = self.samples = self.dispatched = self.receipts = 0
        self.requests = []
        self._asked_at = None
        self._expired_at = None
        self.review = review
        self._suggestion = None
        self.fault = None
        self._busy = False
        self._gate.delegate(0, deadline_ns, list(lower), list(upper))
        self._record("delegate", task=task, generation=generation, goal=goal)

    @property
    def status(self):
        return self._gate.status

    @property
    def uncertain(self):
        return self._gate.outstanding is not None

    def _record(self, op, **fields):
        if self.audit is not None:
            self.audit(dict(pin=self.pin, now=self.now, op=op, **fields))

    def cancel(self, reason):
        """Discard unsent work. Never infer physical exit from shutdown."""
        if self.fault is not None or self.status[0] == "closed":
            return
        self.fault = str(reason)
        try:
            self._gate.veto(self.now)
        finally:
            self.barrier(self.fault)
            self._record("veto", reason=self.fault, uncertain=self.uncertain)

    def _clock(self, index, dt):
        if type(index) is not int or index != self.index:
            raise ValueError("step_discontinuity")
        # Kit reports a float32 dt. The authoritative trace uses the step
        # index and the installed integer period, never accumulated floats.
        if not math.isclose(dt * 1e9, self.period_ns, rel_tol=1e-7):
            raise ValueError("wrong_period")
        self.now = self.index * self.period_ns
        self._gate.tick(self.now)
        if self.status[0] == "retiring":
            reason = self.status[1]
            if reason in ("help_expired", "expired"):
                # Rust has already retired this grant. A second, artificial veto
                # would move the exit barrier and obscure why this run stopped.
                self.fault = reason
                self._suggestion = None
                self.barrier(reason)
                self._record("deadline", reason=reason)
                self._expired_at = self.now
                raise DeadlineExpired(reason)
            raise ValueError(reason)

    def exit_expired(self, index, *, sampled_ns, exited, error_ns=0):
        """Record actual simulator shutdown at the deadline barrier.

        Only the failed pre-step tick can close here. Never use this for an
        uncertain write, a callback fault or an engine that is still advancing.
        There is no task verification after expiry.
        """
        if (
            self._busy
            or self._expired_at is None
            or self.status[0] != "retiring"
            or self.uncertain
            or type(index) is not int
            or index != self.index
            or index * self.period_ns != self._expired_at
        ):
            raise RuntimeError("not_expired")
        if exited is not True:
            raise ValueError("no_exit_proof")
        if (
            type(sampled_ns) is not int
            or sampled_ns != self.now
            or type(error_ns) is not int
            or error_ns != 0
        ):
            raise ValueError("not_at_barrier")
        self._gate.effect(self.now, 1, sampled_ns, error_ns, exited)
        self._record("effect", proof=1, sampled_ns=sampled_ns, error_ns=error_ns, exited=exited)
        self._gate.exit(self.now, 1)
        self._record("exit", outcome=self.status[2])
        return self.status[2]

    def offer(self, pin, request, hint):
        """Queue one hint. Only the next trusted step may deliver it."""
        if pin != self.pin:
            raise ValueError("wrong_binding")
        if self._busy or self.status[0] != "waiting" or self._suggestion is not None:
            raise RuntimeError("wrong_phase")
        if request != len(self.requests):
            raise ValueError("wrong_request")
        if self.review is None:
            raise RuntimeError("no_reviewer")
        self._suggestion = request, hint

    def step(self, index, dt):
        """One pre-physics callback. Consume at most one full-group command."""
        if self.fault is not None or self.status[0] == "closed":
            raise RuntimeError("retired_run")
        if self._busy:
            self.cancel("reentry")
            raise RuntimeError(self.fault)
        self._busy = True
        try:
            self._clock(index, dt)
            if self._dependencies is not None:
                self._dependencies(self)
            if self.status[0] == "waiting" and self._suggestion is not None:
                request, hint = self._suggestion
                self._gate.advise(self.now, request, hint)
                self._record("advise", request=request, hint=hint)
            elif self.status[0] in ("running", "review"):
                self._decision()
            if self.fault is not None:
                raise RuntimeError(self.fault)
            self.index += 1
        except Exception as exc:
            self.cancel(exc)
            raise
        finally:
            self._busy = False

    def _decision(self):
        reading = self.sense(self.now)
        if reading is not None:
            self.samples += 1
            self._gate.observe(
                self.now,
                self.samples,
                reading.sampled_ns,
                reading.error_ns,
                reading.clear,
                list(reading.values),
            )
            self._record(
                "observe",
                sample=self.samples,
                sampled_ns=reading.sampled_ns,
                error_ns=reading.error_ns,
                clear=reading.clear,
                values=reading.values,
            )
        if self.status[0] == "review":
            request, hint = self._suggestion
            if reading is None or not self.review(self.now, reading, hint):
                return
            self._gate.resume(self.now, request, self.samples)
            self._record("resume", request=request, sample=self.samples)
            self._suggestion = None
            return
        proposal = self.decide(self.now, reading)
        if proposal is None:
            return
        if isinstance(proposal, Attention):
            request = len(self.requests) + 1
            self._gate.ask(self.now, request, proposal.reason, proposal.until_ns)
            self._asked_at = self.now
            self.requests.append(proposal.reason)
            self.barrier(proposal.reason)
            self._record(
                "ask", request=request, reason=proposal.reason, until_ns=proposal.until_ns
            )
            return
        if not isinstance(proposal, Action):
            raise TypeError("invalid_choice")
        seq = self.dispatched + 1
        self._gate.propose(
            self.now, seq, self.samples, proposal.expires_ns, list(proposal.values)
        )
        self._record(
            "propose",
            seq=seq,
            sample=self.samples,
            expires_ns=proposal.expires_ns,
            values=proposal.values,
        )
        if self._dependencies is not None:
            self._dependencies(self)
        values, end_ns = self._gate.commit(self.now, seq)
        self.dispatched = seq
        self._record("commit", seq=seq, values=tuple(values), ends_ns=end_ns)
        if self.fault is not None or self.apply(tuple(values), seq) is not True:
            raise RuntimeError("unconfirmed_dispatch")
        self._gate.ack(self.now, seq)
        self.receipts = seq
        self._record("ack", seq=seq)

    def complete(self, index, evidence, *, paused_on_ask=False):
        """Close on the actual simulator clock with independent exit evidence.

        An action-driven host can stop at an ask without advancing physics.
        Only that same callback's tick is eligible for paused completion.
        Free-running simulators use the regular post-step clock.
        """
        if self.fault is not None or self._busy or self.status[0] == "closed":
            raise RuntimeError("retired_run")
        try:
            if paused_on_ask:
                if (
                    type(index) is not int
                    or index != self.index - 1
                    or self.status[0] != "waiting"
                    or self._asked_at != self.now
                    or self.now != index * self.period_ns
                ):
                    raise ValueError("not_paused_on_ask")
            else:
                self._clock(index, self.period_ns / 1e9)
            if self._dependencies is not None:
                self._dependencies(self)
            self._gate.finish(self.now)
            self.barrier("finished")
            self._record("finish")
            self._gate.effect(
                self.now, 1, evidence.sampled_ns, evidence.error_ns, evidence.exited
            )
            self._record(
                "effect",
                proof=1,
                sampled_ns=evidence.sampled_ns,
                error_ns=evidence.error_ns,
                exited=evidence.exited,
            )
            if self.dispatched:
                self._gate.verify(
                    self.now, 1, evidence.target, evidence.constraints, evidence.history
                )
                self._record(
                    "verify",
                    target=evidence.target,
                    constraints=evidence.constraints,
                    history=evidence.history,
                )
            self._gate.exit(self.now, 1)
            self._record("exit", outcome=self.status[2])
            return self.status[2]
        except Exception as exc:
            self.cancel(exc)
            raise


class MuJoCo:
    """Attach explicitly to one MjModel/MjData pair. No process-wide callback."""

    def __init__(self, model, data, run):
        self.model, self.data, self.run = model, data, run
        self._expected = 0.0

    def step(self):
        import mujoco as mj

        try:
            count = self.run.index
            dt = self.model.opt.timestep
            if self.data.time != self._expected:
                raise ValueError("clock_discontinuity")
            self.run.step(count, dt)
            mj.mj_step(self.model, self.data)
            self._expected += dt
            if self.data.time != self._expected:
                raise ValueError("clock_discontinuity")
        except Exception as exc:
            self.run.cancel(exc)
            raise
