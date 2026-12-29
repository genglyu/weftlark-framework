"""Tiny deterministic transfer fixtures. No contacts, robot drivers or live clock.

The policy receives a landmark in task coordinates. A signed permutation and
measured zeros convert a desired *relative offset* to a native setpoint. The
grader receives a separate fixture measurement after the Rust commit.
"""

from dataclasses import asdict, dataclass

from examples.python_peer import ScopedPeer
from weftlark.industrial import cycle
from weftlark.lock import canonical, require
from weftlark.sim.gate import CHANNELS
from weftlark.sim.transport import Lines


@dataclass(frozen=True)
class Axes:
    # Native channel j measures zero[j] + signs[j] * task[order[j]].
    order: tuple[int, ...]
    signs: tuple[int, ...]
    zero: tuple[int, ...]

    def __post_init__(self):
        n = len(self.order)
        if not n or sorted(self.order) != list(range(n)) or len(self.zero) != n:
            raise ValueError("incomplete axis mapping")
        if len(self.signs) != n or any(sign not in (-1, 1) for sign in self.signs):
            raise ValueError("invalid sign")

    def encode(self, target):
        if len(target) != len(self.order):
            raise ValueError("wrong target dimension")
        return [
            z + sign * target[i]
            for i, sign, z in zip(self.order, self.signs, self.zero, strict=True)
        ]

    def decode(self, actual):
        values = [None] * len(self.order)
        for i, sign, z, x in zip(self.order, self.signs, self.zero, actual, strict=True):
            values[i] = (x - z) * sign
        return values


@dataclass(frozen=True)
class Case:
    slot: str
    landmark: tuple[int, ...]
    desired_offset: tuple[int, ...]
    tolerance: int


def controller(landmark, rule, fit):
    return fit.encode([x + delta for x, delta in zip(landmark, rule, strict=True)])


def measure(run, case, plant, write, is_group):
    spot = plant.decode(write)
    residual = [
        x - frame - desired
        for x, frame, desired in zip(spot, case.landmark, case.desired_offset, strict=True)
    ]
    joint = None
    if is_group:
        # A and B can both follow their schedules and still occupy the crossing
        # on the same tick. B also has a finite handover window.
        last, enter = case.landmark[0], spot[0]
        # At the home reference there is no crossing request.
        a = list(range(last + 1)) if case.slot != "home" else []
        b = list(range(enter, enter + 3))
        joint = dict(
            run=run,
            visits={"A": a, "B": b},
            overlap=sorted(set(a) & set(b)),
            on_time=enter <= last + 3,
            followed_schedule=[not a or a[-1] == last, b[0] == write[0]],
        )
        hit = all(joint["followed_schedule"]) and not joint["overlap"] and joint["on_time"]
    else:
        hit = max(map(abs, residual)) <= case.tolerance
    return dict(actual=spot, residual=residual, passed=hit), joint


def config(name, ctx, unit, n):
    return dict(
        v="0.2",
        op="configure",
        resource=name,
        clock="synthetic",
        context=ctx,
        epoch=1,
        floor=0,
        profile="fixture.1",
        frame="task",
        skill="offset",
        revision="1",
        criterion="gauge.1",
        mode="position",
        tick_ns="1000000",
        ttl_ns="10000000",
        inputs=[dict(name=f"mark.{i}", unit=unit) for i in range(n)],
        axes=[
            dict(name=f"setpoint.{i}", unit=unit, min=-200, max=200, max_step=200, initial=0)
            for i in range(n)
        ],
    )


def execute(binary, binding, case, rule, fit, plant, is_group, *, authorized):
    """One fresh Scope 1 run. Only the accepted write reaches the fixture."""
    cfg = binding["configure"]
    run = binding["run"]
    peer = ScopedPeer(run)
    timeline = []
    goal = case.slot
    with Lines([binary, "--scope", run]) as channel:

        def send(op, time, **data):
            source, actor = CHANNELS[op]
            e = (
                cfg
                if op == "configure"
                else dict(v="0.2", resource=cfg["resource"], op=op, **data)
            )
            if actor:
                e.update(by=actor, at_ns=str(time), task=goal, generation=1)
            if op in ("observe", "effect"):
                e.update(
                    clock=cfg["clock"],
                    context=cfg["context"],
                    sampled_ns=str(time),
                    error_ns="0",
                )
            request = dict(scope="1", world="simulation", run=run, source=source, event=e)
            answer = channel.request(request)
            require(answer == peer.process(canonical(request).decode()), "peer_mismatch")
            require(answer["error"] is None and answer["result"]["ok"], "gate_refusal")
            timeline.append([request, answer])
            return answer["result"]

        send("configure", 0)
        grant = {
            k: cfg[k]
            for k in ("profile", "epoch", "context", "skill", "revision", "mode", "criterion")
        }
        send(
            "delegate",
            0,
            **grant,
            goal=goal,
            deadline_ns="20000000",
            lower=[a["min"] for a in cfg["axes"]],
            upper=[a["max"] for a in cfg["axes"]],
        )
        state = {"now": 1_000_000, "reservation": goal, "interlock": True, "ack": False}
        held = []

        def check(name):
            if name == "authorized":
                return authorized()
            if name == "order":
                return goal == case.slot
            if name == "fresh":
                return state["now"] - 1_000_000 < int(cfg["ttl_ns"])
            if name == "reserved":
                return state["reservation"] == goal
            if name == "interlocked":
                return state["interlock"]
            if name == "acknowledged":
                return state["ack"]
            if name == "verified":
                return state["result"]["outcome"] == "success"
            if name == "clearance":
                return send("exit", 6_000_000, proof=1)["phase"] == "closed"
            raise ValueError(name)

        def act(name):
            if name == "observe":
                send("observe", 1_000_000, sample=1, clear=True, values=list(case.landmark))
            elif name == "propose":
                command = controller(case.landmark, rule, fit)
                send(
                    "propose", 2_000_000, seq=1, sample=1, values=command, expires_ns="8000000"
                )
                state["now"] = 3_000_000
            elif name == "commit":
                native = send("commit", state["now"], seq=1)["write"]["values"]
                state["command"] = native
                state["gauge"], state["joint"] = measure(run, case, plant, native, is_group)
                state["ack"] = send("ack", 4_000_000, seq=1)["ok"]
            elif name == "effect":
                send("finish", 5_000_000)
                send("effect", 6_000_000, proof=1, exited=True)
                state["result"] = send(
                    "verify",
                    6_000_000,
                    proof=1,
                    criterion=cfg["criterion"],
                    goal=goal,
                    target="pass" if state["gauge"]["passed"] else "fail",
                    constraints="pass",
                    history="pass",
                )
            else:
                raise ValueError(name)
            return True

        def retain(name):
            held.append(name)
            if timeline and timeline[-1][1]["result"]["phase"] == "running":
                send("revoke", 6_000_000)

        tree = cycle(check, act, retain)
        require("result" in state, "test_interrupted")
        result, gauge, joint, native = (
            state[k] for k in ("result", "gauge", "joint", "command")
        )
        require(
            result["outcome"] == ("success" if gauge["passed"] else "failure"), "wrong_verdict"
        )
        require(
            (tree["status"] == "complete") == gauge["passed"] and bool(held) != gauge["passed"],
            "wrong_exit",
        )
    return dict(
        timeline=timeline,
        tree=tree,
        gauge=gauge,
        command=native,
        verdict=result["outcome"],
        condition=asdict(case),
    ), joint
