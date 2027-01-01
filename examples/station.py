"""Join Capability, Membership and Use at one synthetic station.

The host creates the known facts. No field sent by a provider authenticates
a monitor, proves a physical exit or grants a write.
"""

import argparse
import json
import subprocess
from copy import deepcopy
from pathlib import Path

from examples.lifecycle_peer import identity as digest
from examples.lifecycle_peer import membership, use
from protocol.conformance import read
from weftlark.capability import resolve

PORTS = read("examples/cooperation/joint-ports.json")
EXIT = PORTS["exit"]
SCOPE = dict(
    membership="1", world="simulation", owner="host", run="example", clock="site", clock_epoch=1
)
DEADLINE = "100000000"
BARRIER = 60_000_000
NOW = 65_000_000


def port(fields):
    return {k: fields[k] for k in read("profiles/runtime/capability-v1.json")["port"] if k != "schema"} | {
        "schema": digest(fields)
    }


def catalog(trigger):
    def need(fields, lane=None):
        limits = {} if lane is None else {"lane": ["index", lane, lane]}
        return dict(
            port=port(fields),
            kinds=["service"],
            limits=limits,
            period_ns="1000000",
            within_ns="1000000",
        )

    def provide(name, needs, claims, **requires):
        return dict(
            kind="service",
            port=needs["port"],
            entry=name,
            implementation=digest(["example", name, needs]),
            selection=None,
            calibration=None,
            period_ns="1000000",
            delay_ns="0",
            rated=needs["limits"],
            resources=claims,
            requires=requires,
        )

    conditions = PORTS["conditions"]
    roles = {
        "A": need(conditions["ready"], 1),
        "B": need(conditions["ready"], 2),
        "time.observer": need(conditions["clock"]),
    }
    offers = {
        k: provide(k, v, ["link." + k] if k != "time.observer" else [])
        for k, v in roles.items()
    }
    offers["station"] = provide("station", need(PORTS[trigger]), ["latch", "site"], **roles)
    scope = dict(
        world=SCOPE["world"], host="host", clock="site", epoch=1, context=digest("cell")
    )
    checks = {
        k: dict(
            scope=digest(scope),
            offer=digest(dict(id=k, offer=v)),
            selection=None,
            from_ns="0",
            until_ns=DEADLINE,
            status="pass",
            available=v["rated"],
            evidence=digest(["review", k, v]),
        )
        for k, v in offers.items()
    }
    return dict(
        capability="1",
        scope=scope,
        at_ns="0",
        goal=need(PORTS["common"]),
        offers=offers,
        checks=checks,
        busy=[],
        budget=64,
    )


def event(op, at, **fields):
    return dict(op=op, scope=digest(SCOPE), at_ns=str(at), **fields)


def bind(packet, chosen):
    events = []
    members = {}
    claims = []
    for step in chosen["plan"]["steps"]:
        who = step["provider"]
        offer = packet["offers"][who]
        members[who] = dict(incarnation=3, manifest=digest({"offers": {who: offer}}))
        claims += offer["resources"]
        events.append(event("join", 0, member=who, until_ns=DEADLINE, **members[who]))
    selection = dict(
        scope=digest(SCOPE),
        job="pair",
        members=members,
        plan=chosen["plan_id"],
        claims=sorted(claims),
        until_ns=DEADLINE,
    )
    assert members.keys() == EXIT["members"].keys() and set(claims) == EXIT["claims"].keys()
    events.append(event("bind", 0, selection=selection))
    events.append(event("check", 40_000_000, job="pair", pin=digest(selection)))
    return selection, events


def ticket(selection):
    grant = dict(
        task="pair",
        generation=7,
        resource="latch",
        epoch=5,
        goal="pulse",
        criterion="independent",
        mode="shared_edge",
        profile="common.1",
        skill="station",
        revision="v1",
        context="cell",
        lower=[1],
        upper=[1],
        deadline_ns="90000000",
        accepted_ns="0",
        seq=1,
        expires_ns="80000000",
        action=digest([1]),
        run=SCOPE["run"],
        membership=digest(selection),
    )
    return dict(grant=grant, monitor_epoch=2, loss_counter=0, mapping_epoch=11)


def intent(selection, t):
    fields = t["grant"]
    it = {
        k: fields[k]
        for k in (
            "resource",
            "task",
            "generation",
            "seq",
            "action",
            "epoch",
            "run",
            "membership",
            "accepted_ns",
            "deadline_ns",
            "expires_ns",
        )
    }
    requirements = {}
    for source in ("A", "B", "time.observer", "station"):
        ref = dict(source=source, clock="site", epoch=1)
        requirements[source] = dict(
            **ref,
            phase="continuous",
            ttl_ns="80000000",
            mapping=digest([ref, SCOPE, t["mapping_epoch"], "identity", DEADLINE]),
        )
    return dict(
        **it,
        use="1",
        pin=digest(["simulated.installation", selection, t]),
        plan=selection["plan"],
        plan_until_ns=DEADLINE,
        member="station",
        clock="site",
        clock_epoch=1,
        watch_ns="10000000",
        tick_ns="1000000",
        requirements=requirements,
    )


def usage(issued, selection, current, change):
    it = intent(selection, issued)
    stamp = "39000000"
    facts = {
        name: dict(
            sample=1,
            evidence=digest([name, stamp, digest(issued)]),
            mapping=req["mapping"],
            lower_ns=stamp,
            upper_ns=stamp,
            arrived_ns=stamp,
            state="pass",
            until_ns=DEADLINE,
        )
        for name, req in it["requirements"].items()
    }
    if change == "clock_unknown":
        facts["time.observer"].update(mapping=None, lower_ns=None, upper_ns=None)
    # Trusted status over the interval, never inferred from matching endpoints.
    authority = {"gap": "unknown", "revoked": "fail"}.get(change, "pass")
    first = dict(
        at_ns="40000000",
        current=digest(intent(selection, current)),
        authority=authority,
        bound_ns="0",
        facts=facts,
    )
    # Separate synthetic observations. Only the reference fixture records an edge.
    actual = dict(
        intent=digest(it),
        proof=digest(["pulse", change, it]),
        written=change == "reference",
        at_ns=first["at_ns"],
        intact="pass" if change == "reference" else "unknown",
    )
    if change == "no_record":
        actual = None
    return dict(intent=it, first=first, actual=actual, watch=[])


def release_evidence(selection, barrier):
    # Each record is produced by an independent simulated verifier after retirement.
    return {
        group: {
            name: dict(
                group=group,
                object=name,
                kind=kind,
                selection=digest(selection),
                barrier=barrier,
                sampled_ns="64000000",
                until_ns="75000000",
                issuer="verifier." + name,
                verdict="pass",
                raw=digest(["synthetic", kind, name, barrier]),
            )
            for name, kind in items.items()
        }
        for group, items in EXIT.items()
    }


def release(selection, barrier, proofs, verified):
    """Project only previously verified evidence of the specified purpose.

    The verifier maintains an independent set of accepted record digests.
    Incomplete evidence is submitted here only to exercise offline refusals.
    """
    groups = {"members": {}, "claims": {}}
    first, end = NOW, int(DEADLINE)
    for group, expected in EXIT.items():
        for name, kind in expected.items():
            proof = proofs[group].get(name)
            if not proof or digest(proof) not in verified:
                continue
            if (proof["group"], proof["object"], proof["kind"], proof["issuer"]) != (
                group,
                name,
                kind,
                "verifier." + name,
            ):
                continue
            if (proof["selection"], proof["barrier"], proof["verdict"]) != (
                digest(selection),
                barrier,
                "pass",
            ):
                continue
            stamp, deadline = int(proof["sampled_ns"]), int(proof["until_ns"])
            if not BARRIER < stamp <= NOW < deadline:
                continue
            groups[group][name] = digest(proof)
            first, end = min(first, stamp), min(end, deadline)
    complete = all(groups[k].keys() == EXIT[k].keys() for k in groups)
    return event(
        "release",
        NOW,
        job=selection["job"],
        pin=digest(selection),
        **groups,
        clear="pass" if complete else "unknown",
        sampled_ns=str(first),
        until_ns=str(end),
    )


def audit(target):
    records = {}

    def run(profile, name, data):
        peer = {"capability": resolve, "membership": membership, "use": use}[profile]
        expected = peer(data)
        raw = subprocess.check_output(
            [str((target / ("weftlark-" + profile)).resolve())],
            input=json.dumps(data) + "\n",
            text=True,
            timeout=10,
        )
        assert json.loads(raw) == expected
        records[name] = dict(profile=profile, input=data, result=expected)
        return expected

    separate = run("capability", "separate", catalog("separate"))
    assert separate["error"] == "unavailable"
    cap = catalog("common")
    plan = run("capability", "common", cap)
    selection, events = bind(cap, plan)
    assert run("membership", "bound", dict(scope=SCOPE, events=events))["active"] == ["pair"]
    issued = ticket(selection)
    failures = dict(
        old_grant="replaced",
        new_member="replaced",
        new_mapping="replaced",
        restored="replaced",
        gap="authority_unknown",
        revoked="revoked",
        clock_unknown="untrusted_time",
    )
    for name in ["reference", "no_record", *failures]:
        current = deepcopy(issued)
        if name == "old_grant":
            current["grant"]["upper"] = [2]
        if name == "new_member":
            next_selection = deepcopy(selection)
            next_selection["members"]["B"]["incarnation"] += 1
            current["grant"]["membership"] = digest(next_selection)
        if name == "new_mapping":
            current["mapping_epoch"] += 1
        if name == "restored":
            current["loss_counter"] += 1
        record = usage(issued, selection, current, name)
        result = run("use", name, record)
        assert result["first"]["reason"] == failures.get(name, "ok")
        assert result["actual"]["state"] == {
            "reference": "written",
            "no_record": "unknown",
        }.get(name, "withheld")
    retired = event("retire", BARRIER, job="pair", pin=digest(selection))
    journal = [digest(records["reference"]["input"]), digest(retired)]
    barrier = digest(journal)
    original = release_evidence(selection, barrier)
    variations = {"complete": original}
    for group, items in EXIT.items():
        for name in items:
            x = deepcopy(original)
            del x[group][name]
            variations["missing." + name] = x
    for key, value in dict(
        kind="channel_drained",
        object="B",
        issuer="device",
        selection=digest("old"),
        barrier=digest("earlier"),
        sampled_ns=str(BARRIER),
        until_ns=str(NOW),
        verdict="unknown",
    ).items():
        x = deepcopy(original)
        x["claims"]["site"][key] = value
        variations["wrong." + key] = x
    variations["unverified"] = deepcopy(original)
    for name, proofs in variations.items():
        # Even a genuine record can refer to a different purpose or epoch.
        verified = {digest(p) for g in proofs.values() for p in g.values()}
        if name == "unverified":
            verified.remove(digest(proofs["members"]["station"]))
        event_record = release(selection, barrier, proofs, verified)
        result = run(
            "membership", name, dict(scope=SCOPE, events=[*events, retired, event_record])
        )
        if name == "complete":
            assert not result["held"] and result["results"][-1]["code"] == "ok"
        else:
            assert result["held"] == {k: "pair" for k in selection["claims"]}
            assert result["results"][-1]["code"] == "incomplete"
    return dict(
        authority="simulation_only",
        ticket=issued,
        journal=journal,
        proofs=original,
        cases=records,
    )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", type=Path)
    parser.add_argument("--save", type=Path)
    args = parser.parse_args()
    report = audit(args.target)
    if args.save:
        with args.save.open("x", encoding="utf-8") as stream:
            json.dump(report, stream, sort_keys=True, indent=2)
            stream.write("\n")
    print(f"station: {len(report['cases'])} linked Rust/Python checks")
