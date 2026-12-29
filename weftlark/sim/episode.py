"""One deterministic, closed-loop transfer. Only a successful gate write changes the reference."""

from dataclasses import asdict, dataclass

from .evidence import DWELL, Sensors, Verifier, oracle
from .forecast import plan
from .gate import BINDING, DEADLINE_NS, GOAL, Gate
from .mechanics import TICK_NS, Fixture
from .skill import TARGET_UM, Feedback, Habit, Program
from .transport import Lines


@dataclass(frozen=True)
class Experiment:
    run: str
    fixture: Fixture
    instruments: Sensors
    initial: Program
    monitor: bool = True
    fault: str = "none"
    habit: Habit | None = None

    def __post_init__(self):
        if self.fault not in {"none", "veto", "silent", "late", "cancel", "missing_exit"}:
            raise ValueError("unknown intervention")
        if self.habit and (
            type(self.initial) is not Program
            or self.habit.initial != self.initial.name
            or not self.monitor
        ):
            raise ValueError("local retention requires a matching, monitored program")


class Platform:
    """The only interface that advances physics. No raw state is exposed to the skill."""

    def __init__(self, world, setup):
        self.world = world
        self.sensors = setup.instruments
        initial = world.reset(setup.fixture)
        self.sample = self.sensors.sample(initial)
        self.start = dict(t_ns=0, readings=asdict(self.sample), **initial._asdict())
        self.command = 0
        self.writes = 0
        self.verifier = Verifier()
        self._record = []
        self.feedback = []

    def advance(self, gate, write=None):
        phase = gate.state["phase"]
        if write is None:
            # This fixture's independent pause/exit policy latches the current servo reference.
            # The body can continue moving. Only a sensor check below can establish standstill.
            if phase not in ("waiting", "review", "retiring"):
                raise RuntimeError("holding outside a platform barrier")
        else:
            if (
                phase != "running"
                or write["seq"] != self.writes + 1
                or int(write["ends_ns"]) != gate.now + TICK_NS
                or len(write["values"]) != 1
            ):
                raise RuntimeError("invalid write window or sequence")
            self.command = write["values"][0]
            self.writes += 1

        # The clock stays frozen between final dispatch and this synchronous integration.
        raw = self.world.advance(self.command)
        gate.now += TICK_NS
        self.sample = self.sensors.sample(raw)
        if write is not None:
            gate.send("ack", seq=self.writes)
        self.feedback.append(Feedback(self.command, self.sample.encoder))
        previous = self.verifier.history
        self.verifier.update(gate.now, self.sample, self.command)
        if self.verifier.history == "fail" and previous != "fail":
            # A quality violation stays in the record even if the destination is later reached.
            gate.send("violation", proof=gate.effect(False))
        self._record.append(
            dict(
                t_ns=gate.now,
                phase=phase,
                command=self.command,
                seq=self.writes if write else None,
                readings=asdict(self.sample),
                **raw._asdict(),
            )
        )

    def finalize(self, gate, missing_exit):
        if gate.state["phase"] != "retiring":
            raise RuntimeError("exit without a barrier")
        gate.send("ack", seq=0)
        for i in range(120):
            self.advance(gate)
            gate.send("tick")
            if i + 1 >= DWELL and self.verifier.exited:
                break
        verdict = None
        if not missing_exit:
            proof = gate.effect(self.verifier.exited)
            if gate.state["cause"] == "finished":
                verdict = self.verifier.findings(self.sample)
                gate.send(
                    "verify", proof=proof, goal=GOAL, criterion=BINDING["criterion"], **verdict
                )
            if self.verifier.exited:
                gate.send("exit", proof=proof)
        return verdict

    def export(self):
        return self._record


def operate(gate, platform, initial, monitor=True, fault="none", advisor=plan, habit=None):
    """The provider and solver see only a sequence of committed targets and encoder readings."""
    program = initial
    decisions = []
    ask_time = None
    request = 0
    suggestion = None
    changes = []
    activation = None
    sample = 0
    while True:
        gate.send("tick")
        phase = gate.state["phase"]
        if phase == "retiring":
            if fault == "late" and gate.state["cause"] == "help_expired":
                gate.send(
                    "advise",
                    request=request,
                    goal=GOAL,
                    context=BINDING["context"],
                    hint="gentle",
                    expect="wrong_phase",
                )
            break
        if phase == "waiting":
            if fault == "cancel" and gate.now == ask_time + 2 * TICK_NS:
                gate.send("revoke")
                break
            if gate.now == ask_time + 3 * TICK_NS and fault not in ("silent", "late"):
                history = tuple(platform.feedback)
                if hasattr(advisor, "respond"):
                    decision = advisor.respond(
                        history,
                        request=request,
                        now_ns=gate.now,
                        until_ns=min(ask_time + 12 * TICK_NS, DEADLINE_NS),
                    )
                else:
                    decision = advisor(history)
                decisions.append(decision)
                if decision["selected"] is not None:
                    suggestion = type(initial)(decision["selected"])
                    gate.send(
                        "advise",
                        request=request,
                        goal=GOAL,
                        context=BINDING["context"],
                        hint=suggestion.name,
                    )
            platform.advance(gate)
            continue
        if phase == "running" and (
            platform.command == TARGET_UM or gate.now + TICK_NS >= DEADLINE_NS
        ):
            gate.send("finish")
            break
        sample += 1
        sensed = Feedback(platform.command, platform.sample.encoder)
        clear = not (monitor and sensed.concerning())
        gate.send("observe", sample=sample, clear=clear, values=[sensed.encoder])
        if phase == "review":
            if not clear or gate.now + TICK_NS >= DEADLINE_NS:
                platform.advance(gate)
                continue
            gate.send("resume", request=request, sample=sample)
            program = suggestion
            changes.append(
                dict(request=request, ask_ns=ask_time, resume_ns=gate.now, program=program.name)
            )
        elif not clear:
            request += 1
            ask_time = gate.now
            gate.send(
                "ask",
                request=request,
                reason="tracking_lag",
                until_ns=str(min(gate.now + 12 * TICK_NS, DEADLINE_NS)),
            )
            platform.advance(gate)
            continue
        elif not request and habit and activation is None and habit.matches(program, sensed):
            program = Program(habit.program)
            activation = dict(
                at_ns=gate.now, lag_um=sensed.setpoint - sensed.encoder, program=program.name
            )
        next_command = program.next_target(platform.command)
        seq = platform.writes + 1
        gate.send(
            "propose",
            seq=seq,
            sample=sample,
            values=[next_command],
            expires_ns=str(min(gate.now + 3 * TICK_NS, DEADLINE_NS)),
        )
        if fault == "veto" and seq == 20:
            gate.send("veto", active=True)
            gate.send("commit", seq=seq, expect="wrong_phase")
            break
        write = gate.send("commit", seq=seq)
        platform.advance(gate, write)

    return dict(
        requests=request,
        decisions=decisions,
        changes=changes,
        final_program=program.name,
        activation=activation,
    )


def run(native, world, setup, *, peer=None, advisor=plan):
    with Lines([str(native), "--scope", setup.run]) as io:
        gate = Gate(io, setup.run, peer, setup.initial.revision)
        platform = Platform(world, setup)
        decisions = operate(
            gate, platform, setup.initial, setup.monitor, setup.fault, advisor, setup.habit
        )
        findings = platform.finalize(gate, setup.fault == "missing_exit")
    # Scoring is deliberately after simulator control and evidence acceptance have ended.
    path = platform.export()
    return dict(
        setup=asdict(setup),
        result=gate.state,
        findings=findings,
        events=gate.events,
        writes=platform.writes,
        peak_lag_um=platform.verifier.lag,
        peak_speed_um_s=platform.verifier.peak,
        duration_ns=gate.now,
        start=platform.start,
        path=path,
        truth=oracle(path),
        **decisions,
    )
