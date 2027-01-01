"""Independent offline Weftlark peer. Uses the specification and Python 3.10+ only.

Each input is one JSON event, each output a decision at the simulated write point.
Run in a new process for each resource history.
"""

import json
import re
import sys
from pathlib import Path

WIRE = json.loads((Path(__file__).resolve().parents[1] / "protocol/base/wire.json").read_text())
LIVE = {"running", "waiting", "review"}
LIMITS = {
    "i32": (-(2**31), 2**31),
    "positive": (1, 2**32),
    "u32": (0, 2**32),
    "step": (1, 2**31),
}


class Refusal(Exception):
    pass


def require(condition, code):
    if not condition:
        raise Refusal(code)


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "invalid_event")
    return obj


def decode_fields(fields, obj):
    require(isinstance(obj, dict) and fields.keys() == obj.keys(), "invalid_event")
    return {key: decode(kind, obj[key]) for key, kind in fields.items()}


def decode(kind, value):
    if kind in LIMITS:
        low, high = LIMITS[kind]
        good = type(value) is int and low <= value < high
    elif kind == "ns":
        require(
            type(value) is str and re.fullmatch(r"0|[1-9][0-9]{0,18}", value), "invalid_event"
        )
        value = int(value)
        good = value < 2**63
    elif kind in ("axes", "inputs", "vector", "readings"):
        require(isinstance(value, list), "invalid_event")
        if kind in ("axes", "vector"):
            require(value, "invalid_event")
        if kind in ("axes", "inputs"):
            fields = WIRE["axis" if kind == "axes" else "input"]
            return [decode_fields(fields, item) for item in value]
        return [decode("i32", item) for item in value]
    elif kind in ("token", "version"):
        good = type(value) is str and re.fullmatch(r"[A-Za-z0-9_.-]+", value)
    elif kind == "bool":
        good = type(value) is bool
    else:
        good = value in WIRE["enums"][kind]
    require(good, "invalid_event")
    return value


def parse(line):
    obj = json.loads(line, object_pairs_hook=unique)
    require(isinstance(obj, dict) and type(obj.get("v")) is str, "invalid_event")
    require(obj["v"] == WIRE["version"], "unsupported_version")
    op = obj.get("op")
    require(type(op) is str and op in WIRE["operations"], "invalid_event")
    fields = WIRE["common"] | WIRE["operations"][op][1]
    if op != "configure":
        fields.update(WIRE["timed"])
    if op not in WIRE["resource_only"]:
        fields.update(WIRE["key"])
    if op in WIRE["measured"]:
        fields.update(WIRE["measurement"])
    return decode_fields(fields, obj)


class Peer:
    def __init__(self):
        self.profile = None
        self.now = self.generation = 0
        self.phase, self.cause, self.outcome = "idle", "none", "unknown"
        self.vetoed = False

    def process(self, line):
        write, code = None, "ok"
        try:
            event = parse(line)
        except (ValueError, RecursionError):
            code = "invalid_event"
        except Refusal as error:
            code = str(error)
        else:
            try:
                write = self.handle(event)
            except Refusal as error:
                code = str(error)
        return dict(
            ok=code == "ok",
            code=code,
            generation=self.generation,
            phase=self.phase,
            cause=self.cause,
            outcome=self.outcome,
            write=write,
        )

    def configure(self, e):
        require(self.profile is None, "already_configured")
        inputs = e["inputs"]
        require(len({i["name"] for i in inputs}) == len(inputs), "invalid_profile")
        axes = e["axes"]
        require(0 < e["tick_ns"] < e["ttl_ns"], "invalid_profile")
        require(len(set(a["name"] for a in axes)) == len(axes), "invalid_profile")
        for a in axes:
            require(
                a["min"] < a["max"] and a["min"] <= a["initial"] <= a["max"], "invalid_profile"
            )
        self.profile = e
        self.epoch, self.context = e["epoch"], e["context"]
        self.previous = [a["initial"] for a in axes]

    def retire(self, cause):
        if self.phase in LIVE:
            self.phase, self.cause = "retiring", cause
            self.pending = None
        if self.phase == "retiring":
            self.barrier = self.now
            self.proof_at_barrier = self.proof["proof"] if self.proof else 0

    def advance(self, now):
        require(now >= self.now, "clock_regression")
        self.now = now
        if self.phase in {"waiting", "review"} and now >= self.question["until_ns"]:
            self.retire("help_expired")
        elif self.phase in LIVE and now >= self.grant["deadline_ns"]:
            self.retire("expired")

    def handle(self, e):
        op = e["op"]
        if op == "configure":
            return self.configure(e)
        require(self.profile is not None, "unconfigured")
        require(e["resource"] == self.profile["resource"], "wrong_resource")
        self.advance(e["at_ns"])
        require(e["by"] == WIRE["operations"][op][0], "wrong_role")

        if op == "tick":
            return
        if op == "veto":
            self.vetoed = e["active"]
            if self.vetoed:
                self.retire("vetoed")
            return
        if op == "reconnect":
            require(e["epoch"] > self.epoch, "wrong_epoch")
            self.epoch = e["epoch"]
            self.retire("reconnected")
            return
        if op == "context":
            if e["context"] != self.context:
                self.context = e["context"]
                self.retire("context_changed")
            return
        if op == "delegate":
            return self.delegate(e)
        require(e["generation"] == self.generation, "wrong_generation")
        require(e["task"] == self.grant["task"], "wrong_task")

        if op in ("observe", "effect"):
            self.measure(e)
        elif op in ("ask", "advise", "resume"):
            self.help(e)
        elif op in ("propose", "commit"):
            return self.action(e)
        elif op == "ack":
            if e["seq"] == 0:
                require(self.phase == "retiring", "wrong_phase")
            else:
                require(self.dispatched == e["seq"], "no_dispatch")
        elif op in ("revoke", "finish"):
            require(self.phase in LIVE, "wrong_phase")
            self.retire("revoked" if op == "revoke" else "finished")
        else:
            self.assess(e)

    def delegate(self, e):
        require(self.phase in {"idle", "closed"}, "busy")
        require(not self.vetoed, "vetoed")
        require(e["epoch"] == self.epoch, "wrong_epoch")
        require(
            e["generation"] > max(self.generation, self.profile["floor"]), "wrong_generation"
        )
        keys = ("profile", "skill", "revision", "mode", "criterion")
        require(all(e[k] == self.profile[k] for k in keys), "unsupported")
        require(e["context"] == self.context, "wrong_context")
        require(self.now + self.profile["tick_ns"] < e["deadline_ns"], "invalid_window")
        axes = self.profile["axes"]
        require(len(e["lower"]) == len(e["upper"]) == len(axes), "axis_count")
        for axis, lo, hi in zip(axes, e["lower"], e["upper"], strict=True):
            require(axis["min"] <= lo <= hi <= axis["max"], "out_of_scope")

        self.grant, self.generation = e, e["generation"]
        self.phase, self.cause, self.outcome = "running", "none", "unknown"
        self.sample = self.question = self.pending = self.proof = None
        self.last_seq = self.dispatched = self.end = self.verified = self.barrier = 0
        self.conclusive = False

    def measure(self, e):
        sample = e["op"] == "observe"
        if sample:
            require(self.phase in LIVE, "wrong_phase")
            require(len(e["values"]) == len(self.profile["inputs"]), "input_count")
        require(e["context"] == self.context, "wrong_context")
        require(e["clock"] == self.profile["clock"], "untrusted_time")
        earliest = e["sampled_ns"] - e["error_ns"]
        latest = e["sampled_ns"] + e["error_ns"]
        require(self.grant["at_ns"] <= earliest and latest <= self.now, "unavailable_sample")
        old = self.sample if sample else self.proof
        key = "sample" if sample else "proof"
        if old:
            require(
                e[key] > old[key] and e["sampled_ns"] > old["sampled_ns"],
                key + "_order",
            )
        if sample:
            self.sample, self.pending = e, None
        else:
            self.proof = e

    def fresh_sample(self, e, end):
        obs = self.sample
        require(obs and e["sample"] == obs["sample"], "missing_sample")
        earliest = obs["sampled_ns"] - obs["error_ns"]
        require(end < earliest + self.profile["ttl_ns"], "stale_sample")
        require(obs["clear"], "blocked")
        return earliest

    def help(self, e):
        if e["op"] == "ask":
            require(self.phase == "running", "wrong_phase")
            require(
                not self.question or e["request"] > self.question["request"], "request_order"
            )
            require(self.now < e["until_ns"] <= self.grant["deadline_ns"], "invalid_window")
            self.question, self.phase, self.pending = e, "waiting", None
            return
        advice = e["op"] == "advise"
        require(self.phase == ("waiting" if advice else "review"), "wrong_phase")
        require(self.question["request"] == e["request"], "wrong_request")
        if advice:
            require(e["context"] == self.context, "wrong_context")
            require(e["goal"] == self.grant["goal"], "wrong_goal")
            self.advice, self.phase = e, "review"
        else:
            require(self.fresh_sample(e, self.now) > self.advice["at_ns"], "reobserve")
            self.phase = "running"

    def action(self, e):
        require(self.phase == "running", "wrong_phase")
        commit = e["op"] == "commit"
        p = self.pending if commit else e
        if commit:
            require(p and p["seq"] == e["seq"], "no_candidate")
            require(self.now >= self.end, "overlap")
        else:
            require(p["seq"] > self.last_seq, "sequence_order")
        end = self.now + self.profile["tick_ns"]
        require(end < p["expires_ns"] <= self.grant["deadline_ns"], "invalid_window")
        self.fresh_sample(p, end)
        require(len(p["values"]) == len(self.previous), "axis_count")
        for i, value in enumerate(p["values"]):
            require(self.grant["lower"][i] <= value <= self.grant["upper"][i], "out_of_scope")
            limit = self.profile["axes"][i]["max_step"]
            require(abs(value - self.previous[i]) <= limit, "step_limit")
        if commit:
            self.dispatched, self.previous, self.end = p["seq"], p["values"], end
            self.pending = None
            return dict(seq=e["seq"], ends_ns=str(end), values=self.previous)
        self.last_seq, self.pending = p["seq"], p

    def assess(self, e):
        op = e["op"]
        if op == "exit":
            require(self.phase == "retiring", "wrong_phase")
        elif op == "verify":
            require(self.cause == "finished", "wrong_phase")
            require(self.grant["epoch"] == self.epoch, "wrong_epoch")
            require(self.grant["context"] == self.context, "wrong_context")
            require(e["criterion"] == self.profile["criterion"], "unsupported")
            require(e["goal"] == self.grant["goal"], "wrong_goal")
            require(self.dispatched, "no_dispatch")
        proof = self.proof
        require(proof and e["proof"] == proof["proof"], "missing_proof")
        require(proof["context"] == self.context, "wrong_context")
        earliest = proof["sampled_ns"] - proof["error_ns"]
        require(self.now < earliest + self.profile["ttl_ns"], "stale_proof")
        if op == "violation":
            self.outcome = "failure"
            return
        require(
            e["proof"] > self.proof_at_barrier and earliest >= max(self.barrier, self.end),
            "early_proof",
        )
        if op == "exit":
            require(proof["exited"], "not_exited")
            self.phase = "closed"
            return
        require(not self.conclusive and self.verified != e["proof"], "already_verified")
        self.verified = e["proof"]
        results = {e["target"], e["constraints"], e["history"]}
        if "fail" in results:
            self.outcome, self.conclusive = "failure", True
        elif results == {"pass"}:
            if self.outcome != "failure":
                self.outcome = "success"
            self.conclusive = True


class ScopedPeer:
    """Simulation-only receiver with the run chosen out of band."""

    def __init__(self, run):
        self.config = json.loads(
            (Path(__file__).resolve().parents[1] / "protocol/profiles/runtime/scope-v1.json").read_text()
        )
        self.address = dict(
            scope=self.config["scope"], world="simulation", run=decode("token", run)
        )
        self.peer = Peer()

    def process(self, line):
        reply = dict(self.address, error=None, result=None)
        try:
            p = json.loads(line, object_pairs_hook=unique)
            require(
                isinstance(p, dict) and set(p) == set(self.config["input"]), "invalid_scope"
            )
            require(isinstance(p["event"], dict) and type(p["scope"]) is str, "invalid_scope")
            for field in ("world", "run", "source"):
                decode("token", p[field])
            require(p["scope"] == self.address["scope"], "unsupported_scope")
            require(
                p["world"] in self.config["worlds"] and p["source"] in self.config["sources"],
                "invalid_scope",
            )
            require(p["world"] == self.address["world"], "wrong_world")
            require(p["run"] == self.address["run"], "wrong_run")
            raw = json.dumps(p["event"], separators=(",", ":"))
            try:
                event = parse(raw)
            except Refusal:
                event = None  # Delegate the precise shape or version refusal to the base peer.
            if event:
                require(event["op"] in self.config["sources"][p["source"]], "wrong_source")
            reply["result"] = self.peer.process(raw)
        except Refusal as err:
            reply["error"] = str(err) if str(err) in self.config["errors"] else "invalid_scope"
        except (ValueError, RecursionError):
            reply["error"] = "invalid_scope"
        return reply


if __name__ == "__main__":
    if len(sys.argv) == 1:
        peer = Peer()
    elif len(sys.argv) == 3 and sys.argv[1] == "--scope":
        peer = ScopedPeer(sys.argv[2])
    else:
        sys.exit("usage: python_peer.py [--scope RUN]")
    for line in sys.stdin:
        print(json.dumps(peer.process(line), separators=(",", ":")), flush=True)
