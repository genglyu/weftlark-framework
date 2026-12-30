"""Trusted synthetic supervisor. Run the same cell while external policies enter and leave."""

import argparse
import json
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path

from provider import fingerprint, implementation, port

HERE = Path(__file__).resolve().parent
MS = 1_000_000


class Process:
    def __init__(self, stack, *args):
        self.p = stack.enter_context(
            subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        )

    def call(self, data):
        print(json.dumps(data), file=self.p.stdin, flush=True)
        answer = self.p.stdout.readline()
        if not answer:
            raise RuntimeError(f"{self.p.args} exited unexpectedly")
        return json.loads(answer)

    def disconnect(self):
        self.p.stdin.close()
        if self.p.wait(timeout=5):
            raise RuntimeError(f"{self.p.args} failed")


class Bench:
    def __init__(self, stack, binary, spec, trace):
        self.stack = stack
        self.binary = Process(stack, binary)
        self.ports = json.loads(Path(spec).read_text())
        self.trace = trace
        self.calls = 0
        self.peers = {}
        self.epochs = {}
        self.departures = []
        self.bound = {}
        self.log = []
        self.info = self.host("hello")
        self.now = 0

    def host(self, op, expected="ok", **fields):
        if op != "leave":
            self.poll_processes()
        message = dict(op=op, **fields)
        answer = self.binary.call(message)
        self.calls += 1
        if self.trace:
            print(
                json.dumps({"input": message, "reply": answer}, separators=(",", ":")),
                file=self.trace,
            )
        accepted = (expected,) if isinstance(expected, str) else expected
        if answer["code"] not in accepted:
            raise AssertionError((message, answer, expected))
        return answer

    def poll_processes(self):
        """Local discovery adapter. Never wait for a departed actor to sign out."""
        for name, peer in list(self.peers.items()):
            if peer.p.poll() is None:
                continue
            del self.peers[name]
            epoch = self.epochs.pop(name)
            change = self.host("leave", ("ok", "stale"), member=name, incarnation=epoch)
            self.departures.append((name, epoch, change["retired"]))

    def tick(self, ms, retired=()):
        self.now = ms * MS
        assert self.host("tick", at_ns=str(self.now))["retired"] == list(retired)

    def need(self, station=None):
        spec = self.ports["pair" if station is None else "axis"]
        return dict(
            port=port(spec),
            kinds=[spec["role"]],
            period_ns=spec["period_ns"],
            within_ns=str(MS),
            limits={} if station is None else {"station": ["index", station, station]},
        )

    def join(self, member, epoch, station=None, script="steady.py", until=200):
        self.poll_processes()
        assert member not in self.peers
        if station is None:
            spec = self.ports["pair"]
            offer = dict(
                kind=spec["role"],
                port=port(spec),
                entry="local.pair",
                implementation=fingerprint(spec),
                selection=None,
                calibration=None,
                period_ns=spec["period_ns"],
                delay_ns="0",
                rated={},
                resources=spec["shared"],
                requires={k: self.need(r["station"]) for k, r in spec["requires"].items()},
            )
        else:
            # Only explicitly installed files are launched. Discovery never chooses a program.
            path = HERE / script
            peer = Process(self.stack, sys.executable, "-ESB", str(path))
            offer = peer.call(
                dict(axis=self.ports["axis"], station=station, member=member, incarnation=epoch)
            )
            assert offer["port"] == port(self.ports["axis"]) and offer[
                "implementation"
            ] == implementation(path)
            assert offer["rated"] == {"station": ["index", station, station]} and offer[
                "resources"
            ] == ["motor." + member]
            assert offer["kind"] == "behavior" and not offer["requires"]
        # The simulated host supplies the review. Nothing is certified for physical use.
        review = dict(
            scope=fingerprint(self.info["scope"]),
            offer=fingerprint(dict(id=member, offer=offer)),
            selection=None,
            from_ns="0",
            until_ns=str(500 * MS),
            status="pass",
            available=offer["rated"],
            evidence=fingerprint(["synthetic.review", member, epoch, offer]),
        )
        self.host(
            "join",
            member=member,
            incarnation=epoch,
            offer=offer,
            review=review,
            until_ns=str(until * MS),
        )
        if station is not None:
            self.peers[member] = peer
            self.epochs[member] = epoch

    def bind(self, job, members=None, station=None):
        reply = self.host(
            "bind",
            "ok" if members else "unavailable",
            job=job,
            until_ns=str(150 * MS),
            goal=self.need(station),
        )
        if members:
            s = reply["selection"]
            assert sorted(s["members"]) == sorted(members) and reply["pin"] == fingerprint(s)
            assert s["plan"] == fingerprint(reply["plan"])
            self.bound[job] = reply

    def query(self, job, member):
        q = self.host("sample", job=job, member=member)["request"]
        assert q["membership"] == self.bound[job]["pin"]
        return self.peers[member].call(q)

    def commit(self, job, member, response=None, expected="ok"):
        response = response or self.query(job, member)
        result = self.host("apply", expected, job=job, member=member, reply=response)
        if "history" in result:
            self.log.append(
                (
                    job,
                    member,
                    result["audit"]["actual"]["state"],
                    result["state"]["position_mm"],
                )
            )
            assert result["history"]["intent"]["action"] == fingerprint([response["delta_mm"]])
        return result

    def positions(self, job):
        return {
            x["member"]: (x["position_mm"], x["writes"])
            for x in self.host("state", job=job)["axes"]
        }

    def survey(self, job, missing=None):
        # In this discrete model no motor moves after its last one-tick command.
        old = self.bound[job]
        states = self.host("state", job=job)["axes"]
        assert all(
            s["phase"] in ("retiring", "closed") and int(s["last_end_ns"]) <= self.now
            for s in states
        )

        def proofs(keys):
            return {
                name: fingerprint([old["pin"], name, states, self.now])
                for name in keys
                if name != missing
            }

        return self.host(
            "survey",
            "incomplete" if missing else "ok",
            job=job,
            pin=old["pin"],
            clear="pass",
            members=proofs(old["selection"]["members"]),
            claims=proofs(old["selection"]["claims"]),
        )

    def run(self):
        self.join("pair", 1)
        self.bind("awaiting")
        self.join("A", 1, 1)
        self.join("B", 1, 2)
        self.bind("transfer", ["pair", "A", "B"])
        self.join("C", 1, 3, until=12)
        self.bind("independent", ["C"], 3)
        self.tick(1)
        first_a = self.query("transfer", "A")
        self.commit("transfer", "A", first_a)
        old_b = self.query("transfer", "B")
        self.commit("independent", "C")
        self.tick(2)
        self.join("spare", 1, 1, "bounded.py")
        old = self.bound["transfer"]
        self.host("check", job="transfer", pin=old["pin"])
        self.commit("independent", "C")
        self.peers["B"].disconnect()
        self.commit("transfer", "B", old_b, "retiring")
        assert self.departures == [("B", 1, ["transfer"])]
        partial = self.positions("transfer")
        assert partial == {"A": (1, 1), "B": (0, 0)}
        self.join("B", 2, 2, "bounded.py")
        self.host("leave", "stale", member="B", incarnation=1)
        self.bind("too_soon")
        self.tick(4)
        self.survey("transfer", missing="B")
        for resource in ("handoff", "motor.A", "motor.B"):
            assert self.host("owner", resource=resource)["owner"] == "transfer"
        self.commit("independent", "C")
        self.tick(5)
        self.survey("transfer")
        self.bind("new", ["pair", "spare", "B"])
        assert self.bound["new"]["pin"] != old["pin"]
        new_b = self.query("new", "B")
        self.commit("new", "B", old_b, "wrong_request")
        self.commit("new", "B", new_b)
        self.commit("new", "B", new_b, "no_request")
        self.commit("new", "spare")
        self.host("drain", member="spare", incarnation=1)
        self.tick(6)
        self.commit("new", "B")
        self.commit("new", "spare")
        paired = self.positions("new")
        assert paired == {"spare": (6, 2), "B": (6, 2)}
        self.host("retire", job="new", pin=self.bound["new"]["pin"])
        self.tick(7)
        self.survey("new")
        self.bind("late", ["A"], 1)
        late = self.query("late", "A")
        self.tick(12, ["independent"])
        # Process death can be observed after the local lease already expired.
        self.peers["C"].disconnect()
        self.commit("late", "A", late, "stale")
        assert self.departures[-1] == ("C", 1, [])
        assert self.positions("late") == {"A": (1, 0)}
        other = self.positions("independent")
        assert (
            other == {"C": (3, 3)}
            and self.host("owner", resource="motor.C")["owner"] == "independent"
        )
        self.tick(13)
        self.survey("late")
        self.peers["A"].disconnect()
        self.join("A", 2, 1, "bounded.py")
        self.bind("resume", ["A"], 1)
        self.tick(14)
        current = self.query("resume", "A")
        self.commit("resume", "A", first_a, "wrong_request")
        self.commit("resume", "A", current)
        self.tick(15)
        self.commit("resume", "A")
        final = self.positions("resume")
        assert final == {"A": (6, 2)}
        self.host("retire", job="resume", pin=self.bound["resume"]["pin"])
        self.tick(16)
        self.survey("resume")
        assert self.host("owner", resource="motor.A")["owner"] is None
        assert self.host("owner", resource="motor.C")["owner"] == "independent"
        assert self.info == self.host("hello")
        assert self.departures[-1] == ("A", 1, [])
        return dict(
            same_process=True,
            departures=self.departures,
            calls=self.calls,
            partial=partial,
            rebound_pair=paired,
            independent=other,
            reinstalled=final,
            held=["motor.C"],
            attempts=self.log,
        )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O so that the simulation checks are enabled")
    parser = argparse.ArgumentParser()
    parser.add_argument("binary")
    parser.add_argument("ports")
    parser.add_argument("--trace")
    args = parser.parse_args()
    with ExitStack() as resources:
        log = (
            resources.enter_context(open(args.trace, "x", encoding="utf-8"))
            if args.trace
            else None
        )
        result = Bench(resources, args.binary, args.ports, log).run()
        print(json.dumps(result, indent=2, sort_keys=True))
