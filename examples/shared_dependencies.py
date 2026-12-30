"""Five virtual stations. No devices, grants, clocks or simulator processes.

The Rust downstream program sees only a catalog, membership events and the
trusted monitor reports available at each check. The fault schedule, detection
timeline and the comparison with ground truth stay on the test side.
"""

import argparse
import json
import subprocess
from itertools import product
from pathlib import Path

from examples.lifecycle_peer import identity, unique
from weftlark.capability import resolve

MS = 1_000_000
FAULT = 7 * MS
POINTS = (6 * MS, FAULT, 8 * MS, 8_250_000, 8_500_000)


def fixture():
    """One common feed, another independent feed and an eligible slower spare."""
    scope = dict(
        membership="1",
        run="shared",
        owner="lab",
        clock="plant",
        world="simulation",
        clock_epoch=1,
    )
    end = str(80 * MS)
    directory = {}

    def need(interface, frame, kind):
        return dict(
            port=dict(
                interface=interface,
                revision="1",
                mode="check",
                frame=frame,
                unit="bit",
                result="status",
                on_loss="veto",
                schema=identity([interface, frame]),
            ),
            kinds=[kind],
            period_ns=str(MS),
            within_ns=str(MS),
            limits={},
        )

    def add(member, name, requested, delay=1000, resources=(), **inputs):
        (kind,) = requested["kinds"]
        directory[member] = {
            name: dict(
                kind=kind,
                port=requested["port"],
                entry=name,
                implementation=identity(["code", name]),
                selection=None,
                calibration=identity(["cal", name]) if kind == "sensor" else None,
                period_ns=str(MS),
                delay_ns=str(delay),
                rated={},
                resources=list(resources),
                requires=inputs,
            )
        }

    shared = need("reference.live", "common", "sensor")
    separate = need("reference.live", "isolated", "sensor")
    add("common", "ref.live", shared)
    add("spare", "ref.spare", shared, delay=8000)
    add("other", "ref.private", separate)
    goals = []
    for i in range(len(POINTS)):
        local = need("adapter.live", f"cell.{i}", "adapter")
        goal = need("station.check", f"cell.{i}", "service")
        add(f"reader.{i}", f"watch.{i}", local, feed=separate if i == 3 else shared)
        add(f"cell.{i}", f"gate.{i}", goal, clock=local, resources=[f"slot.{i}"])
        goals.append(goal)
    offers = {p: o for group in directory.values() for p, o in group.items()}
    context = dict(
        world="simulation",
        host="lab",
        clock="plant",
        epoch=1,
        context=identity("synthetic.station"),
    )
    proofs = {
        p: dict(
            scope=identity(context),
            offer=identity(dict(id=p, offer=o)),
            selection=None,
            from_ns="0",
            until_ns=end,
            status="pass",
            available={},
            evidence=identity(["review", p]),
        )
        for p, o in offers.items()
    }
    units = [
        dict(
            job=f"test.{i}",
            point=str(POINTS[i]),
            request=dict(
                capability="1",
                scope=context,
                goal=goal,
                offers=offers,
                checks=proofs,
                at_ns="0",
                busy=[],
                budget=128,
            ),
        )
        for i, goal in enumerate(goals)
    ]
    return dict(start="0", until=end, scope=scope, directory=directory, units=units)


def bindings(site, instance):
    """Independent reconstruction from the chosen steps, never a handwritten roster."""
    installed = {}
    for member, group in site["directory"].items():
        for name, offer in group.items():
            assert name not in installed
            installed[name] = member, offer
    return [_binding(unit, site, instance, installed) for unit in site["units"]]


def _binding(unit, site, instance, installed):
    request = unit["request"]
    assert request["at_ns"] == site["start"] and not request["busy"]
    solution = resolve(request)
    assert solution["error"] is None
    plan = solution["plan"]
    steps = iter(plan["steps"])
    route, claims, members = [], [], {}

    def walk(need):
        name = next(steps)["provider"]
        member, offer = installed[name]
        assert offer == request["offers"][name] and offer["port"] == need["port"]
        assert offer["kind"] in need["kinds"]
        members[member] = dict(
            incarnation=instance, manifest=identity(dict(offers=site["directory"][member]))
        )
        claims.extend(offer["resources"])
        node = dict(provider=name, member=member, requires={})
        route.append(node)
        for slot, child in sorted(offer["requires"].items()):
            node["requires"][slot] = walk(child)
        return name

    walk(request["goal"])
    assert next(steps, None) is None
    selection = dict(
        scope=identity(site["scope"]),
        job=unit["job"],
        plan=solution["plan_id"],
        members=members,
        claims=sorted(claims),
        until_ns=str(min(int(site["until"]), int(plan["until_ns"]))),
    )
    return dict(selection=selection, plan=plan, pin=identity(selection), route=route)


def sample(binding, mode, start, point, unavailable):
    """Simulated independent monitor, latched from binding through the check."""
    members = binding["selection"]["members"]
    result = {}
    for port in binding["route"]:
        name, member = port["provider"], port["member"]
        reference = dict(
            selection=binding["pin"],
            provider=name,
            member=member,
            instance=members[member]["incarnation"],
            monitor=mode,
            epoch=1,
            loss_count=0,
        )
        result[name] = dict(
            identity=reference,
            from_ns=str(start),
            through_ns=str(point),
            intact="fail" if member in unavailable else "pass",
        )
    return dict(op="check", job=binding["selection"]["job"], at_ns=str(point), reports=result)


def run(binary, site, instance, expected, events, channel="interlock"):
    # Send no fault oracle, job roster, expected plan, stored decisions or future observations
    # to the decision callback. The offline driver dispatches the events in order.
    units = [
        dict(
            job=u["job"],
            request={k: u["request"][k] for k in ("scope", "budget", "goal", "checks")},
        )
        for u in site["units"]
    ]
    data = {k: site[k] for k in ("start", "until", "scope", "directory")}
    data.update(instance=instance, units=units, monitor=channel, events=events)
    result = json.loads(
        subprocess.check_output(
            [str(binary.resolve())],
            input=json.dumps(data, separators=(",", ":")) + "\n",
            text=True,
            timeout=120,
        ),
        object_pairs_hook=unique,
    )
    assert result.pop("bindings") == expected
    held = {c: b["selection"]["job"] for b in expected for c in b["selection"]["claims"]}
    assert result["held"] == held
    checks = [e for e in events if e["op"] == "check"]
    for request, answer in zip(checks, result["checks"], strict=True):
        assert answer["job"] == request["job"] and answer["last_block_ns"] == request["at_ns"]
        assert answer["actual"] is None
        if answer["access"] != "ok":
            assert answer["health"] is None and answer["decision"] == "fail"
    return result


def withdraw(member, at):
    return dict(op="withdraw", member=member, at_ns=str(at))


def sequence(binary, site, chosen, member, occurred, detected, registered, *, gap=False):
    """Fault, detector and directory times. Each station has a separate check instant."""
    assert (member is None) == (occurred is None)
    if detected is not None:
        assert occurred <= detected
    if registered is not None:
        assert detected is not None and detected <= registered
    events = []
    for b, t in zip(chosen, POINTS, strict=True):
        # Independent latched interlock, distinct from the delayed management detector.
        failed = [member] if occurred is not None and t >= occurred else []
        event = sample(b, "interlock", site["start"], t, failed)
        if gap and t >= FAULT:
            # Independent evidence stops *regardless* of whether the clock failed.
            event["reports"].pop("ref.live", None)
        events.append(event)
    if registered is not None:
        events.append(withdraw(member, registered))
    events.sort(key=lambda e: (int(e["at_ns"]), e["op"] == "check"))
    outcome = run(binary, site, 5, chosen, events)
    before_detection, after_detection, unlocated = [], [], []
    for check, t, b in zip(outcome["checks"], POINTS, chosen, strict=True):
        assert int(check["last_block_ns"]) == t
        affected = (
            occurred is not None and member in b["selection"]["members"] and t >= occurred
        )
        accessible = not (affected and registered is not None and registered <= t)
        assert accessible == (check["access"] == "ok")
        if accessible and affected:
            if detected is None:
                unlocated.append(check["job"])
            elif t < detected:
                before_detection.append(check["job"])
            else:
                after_detection.append(check["job"])
        if gap and accessible and t >= FAULT and "common" in b["selection"]["members"]:
            assert check["decision"] == "unknown"
        else:
            assert check["decision"] == ("fail" if affected else "pass")
    return dict(
        fault=member,
        occurred_ns=None if occurred is None else str(occurred),
        detected_ns=None if detected is None else str(detected),
        registered_ns=None if registered is None else str(registered),
        interlock_gap=gap,
        observation_digest=identity(events),
        before_detection=before_detection,
        after_detection=after_detection,
        unknown_detection=unlocated,
        **outcome,
    )


def intervals(binary, site, chosen):
    """Hold directory access constant while changing only the independent evidence."""
    outcomes = {}
    for name in (
        "covered",
        "missing",
        "late_start",
        "old_end",
        "future",
        "unknown",
        "new_monitor",
        "loss_recovered",
        "different_selection",
        "old_instance",
        "different_port",
    ):
        events = []
        for i in range(3):
            at = FAULT + i
            e = sample(chosen[1], "interval", 0 if i == 0 else at - 1, at, [])
            if i == 1:
                proof = e["reports"]["ref.live"]
                if name == "missing":
                    del e["reports"]["ref.live"]
                if name == "late_start":
                    proof["from_ns"] = str(at)
                if name == "old_end":
                    proof["through_ns"] = str(at - 1)
                if name == "future":
                    proof["through_ns"] = str(at + 1)
                if name == "unknown":
                    proof["intact"] = "unknown"
                if name == "new_monitor":
                    proof["identity"]["epoch"] += 1
                if name == "loss_recovered":
                    proof["identity"]["loss_count"] += 1
                if name == "different_selection":
                    proof["identity"]["selection"] = chosen[2]["pin"]
                if name == "old_instance":
                    proof["identity"]["instance"] -= 1
                if name == "different_port":
                    proof["identity"]["provider"] = "ref.spare"
            events.append(e)
        result = run(binary, site, 5, chosen, events, "interval")
        assert all(c["access"] == "ok" for c in result["checks"])
        states = [c["decision"] for c in result["checks"]]
        expected = (
            "pass"
            if name == "covered"
            else (
                "unknown"
                if name in {"missing", "late_start", "old_end", "future", "unknown"}
                else "fail"
            )
        )
        assert states == ["pass", expected, expected]
        outcomes[name] = states
    return outcomes


def shared_owner(binary):
    """A healthy sibling port on the selected member cannot fill an evidence gap."""
    site = fixture()
    directory = site["directory"]
    directory["joined"] = {**directory.pop("common"), **directory.pop("spare")}
    directory["common"] = directory.pop("other")
    chosen = bindings(site, 5)
    assert ["joined" in b["selection"]["members"] for b in chosen] == [
        True,
        True,
        True,
        False,
        True,
    ]
    checked = 0
    for channel in ("interlock", "interval"):
        for missing in product((False, True), repeat=3):
            events, expected = [], []
            for b in chosen:
                event = sample(b, channel, 0, FAULT, [])
                reports = event["reports"]
                if "ref.live" in reports:
                    live = reports["ref.live"]
                    reports["ref.spare"] = dict(
                        live, identity=dict(live["identity"], provider="ref.spare")
                    )
                veto = {}
                for step, absent in zip(b["route"], missing, strict=True):
                    if absent:
                        del reports[step["provider"]]
                        veto[step["provider"]] = "unknown"
                events.append(event)
                expected.append(veto)
            result = run(binary, site, 5, chosen, events, channel)
            for answer, veto in zip(result["checks"], expected, strict=True):
                assert answer["access"] == "ok" and answer["veto"] == veto
                assert answer["decision"] == ("unknown" if veto else "pass")
                checked += 1
    return checked


def exercise(binary):
    site = fixture()
    chosen = bindings(site, 5)
    assert all(len(b["route"]) == 3 for b in chosen)
    assert [i for i, b in enumerate(chosen) if "common" in b["selection"]["members"]] == [
        0,
        1,
        2,
        4,
    ]
    assert all("spare" not in b["selection"]["members"] for b in chosen)
    detect, notice = FAULT + 500_000, FAULT + 1_500_000
    cases = {
        "instant": ("common", FAULT, FAULT, FAULT),
        "notice_one_ns_late": ("common", FAULT, FAULT, FAULT + 1),
        "delayed": ("common", FAULT, detect, notice),
        "slow_detection": ("common", FAULT, notice, notice),
        "silent": ("common", FAULT, detect, None),
        "one_ns_later": ("common", FAULT + 1, detect, None),
        "local": ("reader.1", FAULT, None, None),
        "standby": ("spare", FAULT, FAULT, FAULT),
    }
    runs = {k: sequence(binary, site, chosen, *v) for k, v in cases.items()}
    runs["missing_feed"] = sequence(binary, site, chosen, *cases["delayed"], gap=True)
    # Distinct physical histories can be indistinguishable at the final check.
    runs["blind_loss"] = sequence(binary, site, chosen, "common", FAULT, None, None, gap=True)
    runs["blind_healthy"] = sequence(binary, site, chosen, None, None, None, None, gap=True)
    for field in ("observation_digest", "checks"):
        assert runs["blind_loss"][field] == runs["blind_healthy"][field]
    assert runs["notice_one_ns_late"]["after_detection"] == ["test.1"]
    assert runs["instant"]["checks"][1]["access"] == "retiring"
    assert runs["delayed"]["before_detection"] == ["test.1"]
    assert runs["delayed"]["after_detection"] == ["test.2"]
    assert runs["slow_detection"]["before_detection"] == ["test.1", "test.2"]
    assert runs["slow_detection"]["checks"] == runs["delayed"]["checks"]
    assert runs["delayed"]["checks"][-1]["access"] == "retiring"
    assert runs["delayed"]["checks"][1]["veto"] == {"ref.live": "fail"}
    assert runs["local"]["checks"][1]["veto"] == {"watch.1": "fail"}
    assert not runs["standby"]["retired_at_notice"]
    assert runs["missing_feed"]["checks"][3]["decision"] == "pass"
    assert runs["one_ns_later"]["checks"][1]["decision"] == "pass"
    return dict(
        three_levels=[b["route"] for b in chosen],
        runs=runs,
        intervals=intervals(binary, site, chosen),
        shared_owner_checks=shared_owner(binary),
        actual_writes_observed=None,
    )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--save", type=Path)
    args = parser.parse_args()
    result = exercise(args.binary)
    if args.save:
        with args.save.open("x", encoding="utf-8") as output:
            json.dump(result, output, indent=2, sort_keys=True)
            output.write("\n")
    print("scenario | occurred_ns detected_ns registered_ns | last_block_ns", *POINTS)
    for name, replay in result["runs"].items():
        print(
            name,
            "|",
            *(replay[k] or "-" for k in ("occurred_ns", "detected_ns", "registered_ns")),
            "|",
            *(c["decision"] for c in replay["checks"]),
        )
    print(
        "intervals",
        len(result["intervals"]),
        "| shared owner checks",
        result["shared_owner_checks"],
    )
    print("no equipment writes observed")
