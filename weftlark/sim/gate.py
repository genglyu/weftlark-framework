"""Scoped, synchronous client for the native gate. The plant clock never runs during IPC."""

import json

from .mechanics import TICK_NS

CHANNELS = {
    "configure": ("local", None),
    "delegate": ("local", "issuer"),
    "revoke": ("local", "issuer"),
    "veto": ("local", "platform"),
    "tick": ("local", "platform"),
    "observe": ("measurement", "observer"),
    "ask": ("local", "provider"),
    "advise": ("forecast", "advisor"),
    "resume": ("local", "provider"),
    "propose": ("local", "provider"),
    "commit": ("local", "writer"),
    "ack": ("receipt", "device"),
    "finish": ("local", "provider"),
    "effect": ("measurement", "observer"),
    "violation": ("assessment", "verifier"),
    "verify": ("assessment", "verifier"),
    "exit": ("local", "platform"),
}
BINDING = {
    "profile": "rail.1",
    "skill": "push",
    "revision": "1",
    "mode": "position",
    "criterion": "station.160.v1",
    "context": "gauge.1",
    "epoch": 1,
}
GOAL = "station.160"
CLOCK = "simulation.ns"
DEADLINE_NS = 3_200_000_000


def profile(revision):
    return BINDING | dict(
        revision=revision,
        frame="rail",
        clock=CLOCK,
        floor=0,
        tick_ns=str(TICK_NS),
        ttl_ns=str(3 * TICK_NS),
        inputs=[dict(name="tool.encoder", unit="um")],
        axes=[dict(name="x", unit="um", min=0, max=150_000, max_step=2500, initial=0)],
    )


def configuration(revision):
    return dict(v="0.2", op="configure", resource="rail", **profile(revision))


class Gate:
    def __init__(self, io, run, peer, revision):
        self.io = io
        self.scope = dict(scope="1", world="simulation", run=run)
        self.peer = peer
        self.events = []
        self.now = 0
        self.proof = 0
        self.state = None
        binding = BINDING | {"revision": revision}
        self.send("configure", **profile(revision))
        self.send(
            "delegate",
            **binding,
            goal=GOAL,
            lower=[0],
            upper=[120_000],
            deadline_ns=str(DEADLINE_NS),
        )

    def send(self, op, *, expect="ok", **fields):
        source, actor = CHANNELS[op]
        event = dict(v="0.2", op=op, resource="rail", **fields)
        if actor:
            event.update(by=actor, at_ns=str(self.now))
        if op not in ("configure", "tick", "veto"):
            event.update(task="transfer", generation=1)
        if op in ("effect", "observe"):
            event.update(
                clock=CLOCK, context=BINDING["context"], sampled_ns=str(self.now), error_ns="0"
            )
        packet = dict(self.scope, source=source, event=event)
        response = self.io.request(packet)
        if self.peer is not None:
            reference = self.peer.process(json.dumps(packet, allow_nan=False))
            if response != reference:
                raise ValueError(("peer disagreement", packet, response, reference))
        if (
            any(response.get(k) != v for k, v in self.scope.items())
            or response["error"] is not None
        ):
            raise ValueError(("unexpected scope", packet, response))
        self.state = response["result"]
        self.events.append((packet, response))
        if self.state["code"] != expect or self.state["ok"] != (expect == "ok"):
            raise ValueError(("unexpected gate result", packet, response))
        write = self.state["write"]
        if (write is not None) != (op == "commit" and expect == "ok"):
            raise ValueError(("unexpected dispatch", packet, response))
        return write

    def effect(self, exited):
        self.proof += 1
        self.send("effect", proof=self.proof, exited=exited)
        return self.proof
