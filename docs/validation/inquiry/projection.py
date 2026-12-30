"""Turn a logical slot history into read-only Inquiry packets and expected replies."""

from __future__ import annotations

from ..peer.projection import digest
from .order import allocate
from .views import MS, combine


def port(i):
    return f"P{i}"


def verify_originals(exposures, steps):
    # Compare the underlying logs, not their per-projection envelopes.
    # Each archived pair includes both D and E, even in the one-port case.
    originals = set()
    for step in steps:
        for i in step["started"]:
            images, _ = exposures[i]
            for eye in ("D", "E"):
                for kind in ("raw", "scan"):
                    key = images[eye][kind]
                    if key in originals:
                        raise ValueError(
                            f"shared archive input in one batch at {i}/{eye}/{kind}"
                        )
                    originals.add(key)


def question(plan, i, owners, registration):
    needs = {}
    for owner in owners:
        eye, roles = ("D", ["carrier"]) if i == owner else ("E", ["item"])
        if len(owners) == 1:
            roles = ["carrier", "item"]
        needs[port(owner)] = dict(source=f"{eye}.{owner}", roles=roles)
    q = dict(
        member=port(i),
        order=f"order.{plan['batch']}.{i}",
        station=f"station.{i}",
        target=f"tray.{i}",
        keeper=f"fixture.{i}",
        verifier=f"observer.{i}",
        accepted_ns="0",
        ready_by_ns=str(270 * MS),
        until_ns=str(273 * MS),
        ttl_ns=str(250 * MS),
        needs=needs,
    )
    q["occupancy"] = digest(
        [
            "synthetic.occupancy",
            plan["run"],
            plan["batch"],
            plan["clock"],
            plan["clock_epoch"],
            registration,
            {k: plan["ports"][k] for k in needs},
            q,
        ]
    )
    return q


def answer(q, ticket, views, measurement):
    # The recorded photo hash is separate from its synthetic acquisition
    # envelope. Independent projections of it never count as extra coverage.
    parts, sources = {}, []
    for owner, need in q["needs"].items():
        eye = need["source"].split(".")[0]
        evidence = views[eye]
        sources.append(evidence)
        parallel = measurement and measurement["mode"] == "parallel"
        upper = (184 if eye == "D" or parallel else 217) * MS
        arrival = (
            measurement["observers"][eye]["arrived_ns"]
            if measurement
            else (220 if eye == "D" else 247) * MS
        )
        raw = digest(
            [
                "synthetic.capture",
                q["occupancy"],
                need["source"],
                evidence["raw"],
                evidence["scan"],
            ]
        )
        parts[owner] = dict(
            ticket=ticket,
            source=need["source"],
            raw=raw,
            support=evidence["support"],
            state="fail" if evidence["conflict"] else "pass",
            lower_ns=str(38 * MS),
            upper_ns=str(upper),
            arrived_ns=str(arrival),
        )
    ready, check, checked = 249 * MS, 270 * MS, 270_500_000
    if measurement:
        ready, check, checked = (measurement[k] for k in ("ready", "at", "end"))
    custody = dict(
        ticket=ticket,
        occupancy=q["occupancy"],
        source=q["keeper"],
        from_ns=str(38 * MS),
        through_ns=str(checked),
        state="pass" if not measurement or measurement["present"] else "unknown",
    )
    custody["proof"] = (
        digest(["synthetic.custody", custody]) if custody["state"] == "pass" else None
    )
    response = dict(
        ticket=ticket,
        parts=parts,
        ready_ns=str(ready),
        check_ns=str(check),
        bound_ns=str(2 * MS),
        checked_ns=str(checked),
        custody=[custody],
        unique=None,
    )
    grade = {"seen": "pass", "unknown": "unknown", "conflict": "fail"}[combine(*sources)]
    if measurement and not measurement["usable"]:
        grade = "unknown"
    return response, grade


def project(run, batch, needs, priority, count, *, local=False, loss=(), exposures=None):
    owners = sorted({p for ports in needs.values() for p in ports})
    plan = dict(
        world="simulation",
        run=run,
        clock="synthetic",
        clock_epoch=1,
        batch=batch,
        policy="local" if local else "common",
        priority=[f"Q{i}" for i in priority],
        ports={port(p): digest(["synthetic.installation", run, p, 1]) for p in owners},
        held={},
    )
    plan["questions"] = {
        f"Q{i}": question(
            plan, i, needs[i], exposures[i][0]["D"]["registration"] if exposures else None
        )
        for i in needs
    }
    frozen = digest(plan)
    slots, expected, held = [], [], {}
    results = {
        name: dict(slot=None, seen="unknown", unique="unknown") for name in plan["questions"]
    }
    steps, _ = allocate(needs, priority, count, local, loss)
    if exposures is not None:
        verify_originals(exposures, steps)
    for s, step in enumerate(steps, 1):
        acks = {
            k: digest(dict(plan=frozen, slot=s, owner=k))
            for k in plan["ports"]
            if k not in held
        }
        started, answers, returns = {}, {}, {}
        for i in step["started"]:
            name = f"Q{i}"
            q = plan["questions"][name]
            ticket = started[name] = digest(dict(plan=frozen, slot=s, question=name))
            results[name]["slot"] = s
            if exposures is not None:
                answers[name], results[name]["seen"] = answer(q, ticket, *exposures[i])
            for owner in needs[i]:
                k = port(owner)
                claim = dict(ticket=ticket, pin=plan["ports"][k])
                if owner in loss:
                    held[k] = claim
                else:
                    proof = digest(["synthetic.return", claim, k])
                    returns[k] = dict(**claim, state="pass", proof=proof)
        assert set(held) == {port(p) for p in step["after"]}
        slots.append(dict(acks=acks, answers=answers, returns=returns))
        expected.append(
            dict(
                votes={port(p): f"Q{i}" for p, i in step["votes"].items()},
                partial=sorted(map(port, step["orphan"])),
                started=started,
                released=sorted(returns),
                held=held.copy(),
            )
        )
    waits = [v["slot"] - 1 for v in results.values() if v["slot"]]
    metrics = dict(
        requests=len(needs),
        started=len(waits),
        seen=sum(v["seen"] == "pass" for v in results.values()),
        unique=0,
        partial=sum(len(s["partial"]) for s in expected),
        max_wait=max(waits, default=None),
        misses={port(i): int(results[f"Q{i}"]["slot"] is None) for i in needs},
    )
    return dict(plan=plan, slots=slots), dict(
        error=None, plan=frozen, questions=results, slots=expected, metrics=metrics
    )
