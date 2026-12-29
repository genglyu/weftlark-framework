"""Lockstep simulation host. Rust owns the write gate. Python checks every result."""

from copy import copy
from pathlib import Path

from weftlark import transition
from weftlark.lock import canonical, digest, require
from weftlark.sim import transport
from weftlark.sim.gate import CHANNELS
from weftlark.transition import Consult

from . import transition_model as model
from .python_peer import ScopedPeer

CLOCK = "simulation.ns"
GOAL = "move.18"
BIND = dict(
    profile="cart.1",
    skill="move",
    revision="1",
    mode="force",
    criterion="rest.1",
    context="bench.1",
    epoch=1,
)


def ns(tick):
    return str(tick * 10_000_000)


CONFIG = dict(
    v="0.2",
    op="configure",
    resource="cart",
    clock=CLOCK,
    frame="rail",
    floor=0,
    tick_ns=ns(1),
    ttl_ns="24000000",
    inputs=[dict(name="position", unit="um"), dict(name="speed", unit="um_s")],
    axes=[
        dict(
            name="drive",
            unit="mN",
            min=-model.MAX_FORCE,
            max=model.MAX_FORCE,
            initial=0,
            max_step=model.MAX_FORCE,
        )
    ],
    **BIND,
)


def publication(archive):
    skill = Path(model.__file__).read_bytes()
    adapter = Path(__file__).read_bytes()
    lab = Path(__file__).with_name("transition_lab.py").read_bytes()
    contract = canonical(
        dict(
            modes=["steady", "transfer", "track"],
            model=digest(skill),
            checks=digest(lab),
            adapter=digest(adapter),
            preview=archive.put(Path(transition.__file__).read_bytes()),
            scope="one_kg_slider",
            lost="platform_veto",
            review=1,
            transfer=model.TRANSFER,
            recovery=model.RECOVERY,
            limit=model.LIMIT,
        )
    )
    behavior = dict(
        skill=skill,
        monitor=contract,
        verifier=lab,
        planner=lab,
        arbiter=None,
        model=skill,
        memory=None,
    )
    return archive.publish(CONFIG, behavior), behavior, adapter


def install(archive, release, behavior, adapter, binary, plant, simulator, run, scenario):
    environment = dict(
        runtime=binary,
        adapter=adapter,
        transport=Path(transport.__file__).read_bytes(),
        plant=plant,
        calibration=canonical(dict(units="um", error_us=0)),
        scenario=canonical({"simulator": simulator, **scenario}),
    )
    pin = archive.prepare(release, CONFIG, environment, world="simulation", run=run)
    return archive.claim_simulation(pin, behavior | environment)


class Host:
    def __init__(self, io, record):
        self.io = io
        self.run = record["binding"]["run"]
        self.peer = ScopedPeer(self.run)
        self.now = self.seq = self.end = self.ack = 0
        self.events, self.evidence, self.trace = [], {}, None
        self.pin, self.contract = record["pin"], record["installed"]["monitor"]
        self.send("configure", message=record)
        self.send(
            "delegate",
            **BIND,
            goal=GOAL,
            deadline_ns=ns(model.DEADLINE),
            lower=[-model.MAX_FORCE],
            upper=[model.MAX_FORCE],
        )

    def send(self, op, *, message=None, decision=None, branch=None, **fields):
        source, role = CHANNELS[op]
        event = dict(v="0.2", op=op, resource="cart", **fields)
        if op == "configure":
            event = CONFIG
        if role:
            event.update(at_ns=ns(self.now), by=role)
        if op not in ("configure", "veto", "tick"):
            event.update(task="move", generation=1)
        if op in ("observe", "effect"):
            event.update(
                clock=CLOCK, context=BIND["context"], sampled_ns=ns(self.now), error_ns="0"
            )
        packet = dict(scope="1", run=self.run, world="simulation", source=source, event=event)
        raw = message if message is not None else dict(packet=packet, branch=branch)
        result = self.io.request(raw)
        expected = self.peer.process(canonical(packet))
        require(
            expected["error"] is None and expected["result"] == result["result"],
            f"base mismatch {op} {result} {expected}",
        )
        self.state = result["result"]
        require(self.state["ok"] and decision == result["decision"], "decision mismatch")
        barrier = (
            [ns(self.now), self.state["phase"]] if op in ("veto", "finish", "ask") else None
        )
        require(barrier == result["barrier"], "barrier mismatch")
        self.events.append((raw, result))
        return self.state["write"]

    def open(self):
        i = dict(
            transition="1",
            pin=self.pin,
            contract=self.contract,
            run=self.run,
            resource="cart",
            task="move",
            generation=1,
            goal=GOAL,
            clock=CLOCK,
            consult="shift.1",
            source="steady",
            target="track",
            tick_ns=ns(1),
            ttl_ns=CONFIG["ttl_ns"],
            opened_ns=ns(self.now),
            review_ns=ns(1),
            until_ns=ns(62),
            limit_ns=ns(model.LIMIT),
            deadline_ns=ns(model.DEADLINE),
            transfer_ns=ns(model.TRANSFER),
            recovery_ns=ns(model.RECOVERY),
        )
        self.query = Consult(i)
        self.trace = dict(intent=i, checks=[])
        raw = dict(intent=i)
        response = self.io.request(raw)
        require(
            response == dict(result=self.state, decision=None, barrier=None),
            "question opened incorrectly",
        )
        self.events.append((raw, response))

    def observe(self, encoder):
        self.send("observe", sample=self.now + 1, clear=True, values=encoder)

    def stage(self, u, branch):
        self.seq += 1
        self.send(
            "propose",
            branch=branch,
            sample=self.now + 1,
            seq=self.seq,
            values=[u],
            expires_ns=ns(self.now + 2),
        )

    def commit(self, message=None, decision=None):
        write = self.send("commit", seq=self.seq, message=message, decision=decision)
        require(
            write["seq"] == self.seq and write["ends_ns"] == ns(self.now + 1), "bad interval"
        )
        self.end = self.now + 1
        self.last = dict(seq=write["seq"], starts_ns=ns(self.now), ends_ns=write["ends_ns"])
        self.send("ack", seq=self.seq)
        self.ack = self.seq
        return write["values"][0]

    def inspect(self, encoder, arrival, support, preempt):
        state = [x / 1000 for x in encoder] if encoder else None
        recovered = state and model.within(state, model.RECOVERABLE, margin=model.ROUND)
        entry = state and model.within(state, model.ENTRY, margin=model.ROUND)
        released = self.end <= self.now and self.ack == self.seq
        reply = None
        if self.now == arrival:
            reply = dict(intent=self.query.id, arrived_ns=ns(self.now), recommend=True)
        evidence = dict(
            encoder=encoder,
            step=self.now,
            end=self.end,
            ack=self.ack,
            seq=self.seq,
            support=support,
            contract=self.contract,
            pin=self.pin,
        )
        key = digest(canonical(evidence))
        self.evidence[key] = evidence
        frame = (
            dict(
                sample=self.now + 1,
                sampled_ns=ns(self.now),
                error_ns="0",
                clear=True,
                evidence=key,
                recovery="pass" if recovered else "unknown",
                maintain="pass" if model.maintain(state) else "unknown",
                entry="pass" if entry else "fail",
                path="pass" if entry else "unknown",
                release="pass" if released and support else "unknown",
            )
            if encoder
            else None
        )
        check = dict(
            now_ns=ns(self.now),
            current=self.query.id,
            phase=self.state["phase"],
            reply=reply,
            frame=frame,
        )
        # Preview only selects a candidate. Rust rechecks at its own commit boundary.
        preview = copy(self.query).inspect(check)
        if preview["state"] in ("offer", "keep"):
            switch = preview["state"] == "offer"
            self.stage(
                model.feedback(state, model.target(0) if switch else 0),
                "transfer" if switch else "steady",
            )
            if preempt and switch:
                self.send("veto", active=True)
                check.update(current=None, phase=self.state["phase"])
        self.trace["checks"].append(check)
        d = self.query.inspect(check)
        if d["state"] == "inactive":
            return d, None
        require(d == preview, "changed recommendation")
        if d["state"] == "protect":
            self.send("veto", active=True, message=dict(check=check), decision=d)
            return d, None
        return d, self.commit(dict(check=check), d)

    def follow(self, encoder, age, ready, withheld, interrupt):
        state = [x / 1000 for x in encoder]
        covered = model.within(state, model.RECOVERABLE, margin=model.ROUND)
        released = self.end <= self.now and self.ack == self.seq
        evidence = dict(
            encoder=encoder,
            step=self.now,
            age=age,
            ready=ready,
            withheld=withheld,
            ack=self.ack,
            write=self.last,
            contract=self.contract,
            pin=self.pin,
        )
        key = digest(canonical(evidence))
        self.evidence[key] = evidence
        valid = "pass" if covered else "unknown"
        frame = dict(
            sample=self.now + 1,
            sampled_ns=ns(self.now),
            error_ns="0",
            clear=True,
            evidence=key,
            recovery=valid,
            maintain=valid,
            path=valid,
            entry="unknown" if withheld else "pass" if ready else "fail",
            release="pass" if released else "unknown",
        )
        if interrupt:
            self.send("veto", active=True)
        item = dict(
            now_ns=ns(self.now),
            current=None if interrupt else self.query.id,
            phase=self.state["phase"],
            reply=None,
            frame=frame,
        )
        self.trace.setdefault("transfer", []).append(dict(write=self.last, check=item))
        d = self.query.inspect(item, self.last)
        if d["state"] == "advance":
            self.stage(model.feedback(state, model.target(age)), "transfer")
            return d, self.commit(dict(check=item), d)
        if d["state"] == "admit":
            self.send("tick", message=dict(check=item), decision=d)
        elif d["state"] == "protect":
            self.send("veto", active=True, message=dict(check=item), decision=d)
        else:
            require(interrupt and d["state"] == "inactive", "unexpected guard state")
        return d, None
