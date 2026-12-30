"""Rebuild the prospective question before reading any recorded guard claim."""

import ast
import gzip
import hashlib
import json
from collections import Counter

from examples.lifecycle_peer import reply

from ..assistance.archive import MS, canonical, digest, rows, wire
from .archive import cli, document, entries


def history(root, target):
    reports, summary = wire(root, target)
    with gzip.open(root / "data/wire/membership.jsonl.gz") as src:
        probes = Counter()
        for row in map(json.loads, src):
            variant, answer = row["key"][1], row["rust"]
            if variant in ("replace", "exit_missing", "incomplete", "complete"):
                complete = variant == "complete"
                assert ("probe" in answer["active"]) is complete
                assert ("read" in answer["retiring"]) is not complete
                assert answer["held"]["camera.stream"] == ("probe" if complete else "read")
                probes[variant] += complete
    assert probes == {"replace": 0, "exit_missing": 0, "incomplete": 0, "complete": 128}
    summary["rebound_per_128"] = probes
    return reports, summary


def station(root):
    inputs = root / "inputs"
    fleet = document(inputs / "catalog/cell/one-round/manifest.json")["selection"]["fleet"]
    c_panels = {
        k: v for k, v in document(root / "data/site/panels.json").items() if v["target"] == "C"
    }
    # Read one pinned literal as data. Never execute or import an archive module.
    prereqs = next(
        ast.literal_eval(node.value)
        for node in ast.parse((root / "tools/statement.py").read_text()).body
        if isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == "PREREQS"
    )
    purpose = "tray_seen_at_pre_exchange"
    fit = document(inputs / "protocol.json")["fit"]
    return dict(
        world="simulation",
        target="C",
        observer="D",
        recipient="C",
        purpose=purpose,
        group=fleet["fleet"]["selection"],
        task_epoch=1,
        source_epoch=1,
        receiver_epoch=1,
        clock_mapping="pair.frame.3",
        map_version="cell.1",
        base={k: fleet["resources"][k + ".base"]["selection"] for k in "CD"},
        members={k: fleet["resources"][k + ".base"]["fit"] for k in "CD"},
        calibration=digest(c_panels),
        review=digest(["simulation_only", purpose, prereqs, fit]),
    )


def candidate(scope, receipt, accepted):
    plan = digest(
        dict(
            question="preexchange.review",
            role="station",
            epoch=5,
            run=scope["run"],
            original=receipt["key"],
            area=scope["room"],
            clock_receipt=receipt["clock"],
            approved_for_production=False,
        )
    )
    pin = digest(dict(ctx=scope, world="simulation", independent=True, pin=plan))
    requirements = {}
    for name, phase, source in (
        ("item", "entry", "station.independent"),
        ("hold", "continuous", "C.enabled"),
    ):
        mapping = digest(dict(source=source, clock="station", map_epoch=3, ref=plan))
        requirements[name] = dict(
            source=source,
            clock="station",
            phase=phase,
            epoch=5,
            mapping=mapping,
            ttl_ns=str(80 * MS),
        )
    end = str(accepted + 80 * MS)
    return dict(
        use="2",
        pin=pin,
        plan=plan,
        membership=None,
        run=scope["run"],
        member="station",
        resource="answer.only",
        task="review",
        generation=2,
        seq=1,
        action=digest(["record_only", pin]),
        epoch=2,
        clock="station",
        clock_epoch=5,
        accepted_ns=str(accepted),
        expires_ns=end,
        deadline_ns=end,
        plan_until_ns=end,
        tick_ns=str(MS),
        watch_ns=str(10 * MS),
        requirements=requirements,
    )


def planned(root, reports):
    inputs, data = root / "inputs", root / "data"
    station_scope = station(root)
    tray = document(inputs / "portal.json")["tray"]["code"]
    timing, meter = document(inputs / "timing.json"), document(inputs / "meter.json")
    terms = digest([document(inputs / "guard.json"), timing, meter])

    # The frozen task requires the earlier nominal exposure even on the pipeline.
    def earliest(mode):
        schedule = timing["schedules"][mode]
        return (
            min(schedule["camera"], schedule["D"][0], schedule["C"][0]) - timing["clock_error"]
        ) * MS

    assert earliest("original") == 23 * MS and earliest("pipelined") == 38 * MS
    clocks = {
        digest(row): row
        for group in ("timing", "wakeup", "eager")
        for row in rows(data / group / "records.jsonl")
    }
    assert len(clocks) == 768
    expected, counts = {}, Counter()
    for folder in ("metered", "eager-cell"):
        for _, run in entries(data / folder / "runs.json.gz"):
            if not run["full"]:
                continue
            name, config = run["id"], run["config"]
            assert name == digest(config)[:32] and name not in expected
            clock = clocks[config["cost_trace"]]
            unit = config["unit"]
            assert clock["result"] and clock["mode"] == "pipelined"
            assert run["base"] == clock["case"] == f"{config['seed']}-{unit}-{config['view']}"
            report = reports[run["base"]]
            assert report["targets"] == station_scope["calibration"]
            (obs,) = (e for e in run["events"] if e["event"] == "observe")
            r = obs["receipt"]
            t = obs["tick"] * 1000 * MS
            b = t - meter["origin_before_tick_ms"] * MS
            assert r["origin"] == b and r["issued_ns"] == t == b + 300 * MS
            assert r["clock"] == config["cost_trace"] and r["evidence"] == digest(report)
            assert (
                r["at"] == b + clock["check_start"]
                and r["effective_at"] == b + clock["check_end"]
            )
            assert r["effective_at"] < r["deadline"] == b + clock["expiry"] == b + 273 * MS < t
            assert r["seen"] and r["independent_hold"] and not (r["motion"] or r["clearance"])
            scope = dict(
                station_scope,
                run=name,
                order=unit + ".1",
                tray=tray.format(room=unit),
                room=unit,
            )
            accepted = t - 10 * MS
            intent = candidate(scope, r, accepted)
            guards = {}
            for k, source, start in (
                ("authority", "local.authority", accepted),
                ("area", "door.witness", b),
                ("clock", "mapped.clock", b),
                ("custody", "station.lock", b + earliest("original")),
            ):
                basis = digest(
                    ["simulation.guard.start", terms, name, digest(r), k, source, start]
                )
                guards[k] = dict(
                    source=source, mode="interlock", required_from_ns=str(start), basis=basis
                )
            expected[name] = intent, dict(candidate=digest(intent), guards=guards), t
            counts[clock.get("arm", clock["mode"])] += 1
    assert len(expected) == 575 and sum(counts.values()) == 575
    return expected, counts


def check_starts(record, expected, evidence):
    packet = record["request"]
    intent, starts, tick = expected[record["run"]]
    declaration = packet["intent"].copy()
    guards = declaration.pop("guards")
    assert declaration == intent and guards.keys() == starts["guards"].keys()
    first = packet["first"]
    assert first["at_ns"] == str(tick) and first["bound_ns"] == str(2 * MS)
    assert packet["actual"] is None and not packet["watch"]
    ids = [intent["pin"], intent["plan"], intent["action"]]
    ids += [r["mapping"] for r in intent["requirements"].values()]
    ids += [g["contract"] for g in guards.values()]
    ids += [g["proof"] for g in first["coverage"].values()]
    ids += [g["evidence"] for g in first["facts"].values()]
    assert all(k in evidence for k in ids)
    conditions = {}
    for name, need in starts["guards"].items():
        g = guards[name]
        assert g["source"] == need["source"] and g["mode"] == need["mode"]
        wrong = int(g["since_ns"]) > int(need["required_from_ns"])
        conditions[name] = "fail" if wrong else "pass"
        if wrong:
            assert name == "custody" and int(g["since_ns"]) == tick - 1
            assert first["coverage"][name]["from_ns"] == g["since_ns"]
        else:
            assert g["since_ns"] == need["required_from_ns"]
    grade = "fail" if "fail" in conditions.values() else "pass"
    return dict(packet=packet, starts=starts), grade, conditions


def audit(root, target, reports):
    expected, counts = planned(root, reports)
    folder = root / "data/guard-final"
    evidence = set()
    for key, value in entries(folder / "evidence.json.gz"):
        assert digest(value) == key and key not in evidence
        evidence.add(key)
    checked, inputs = set(), hashlib.sha256()
    original, trusted, final = Counter(), Counter(), Counter()
    variants = document(root / "inputs/guard.json")["variants"]
    with (
        gzip.open(folder / "raw.jsonl.gz") as src,
        cli(target / "weftlark-use", "--use2") as old,
        cli(target / "weftlark-use", "--use2-starts") as new,
    ):
        for row, decision in zip(
            map(json.loads, src), rows(folder / "decisions.jsonl"), strict=True
        ):
            payload, grade, conditions = check_starts(row, expected, evidence)
            inputs.update(canonical(payload) + b"\n")
            packet = payload["packet"]
            wire_answer = old(packet)
            assert (
                wire_answer == reply("use2", canonical(packet)) == row["rust"] == row["python"]
            )
            assert wire_answer["error"] is None and wire_answer["actual"]["state"] == "unknown"
            first = wire_answer["first"]
            verdict = first["verdict"] if grade == "pass" else "fail"
            assert new(payload) == dict(
                error=None, wire=wire_answer, conditions=conditions, starts=grade, first=verdict
            )
            variant = row["condition"]
            key = row["run"], variant
            assert key not in checked
            checked.add(key)
            assert row["scope_ok"] is (grade == "pass")
            assert (variant == "mistaken_start") is (grade == "fail")
            assert decision == dict(
                run=row["run"],
                variant=variant,
                eligible=verdict == "pass",
                scope_ok=grade == "pass",
                reason=first["reason"],
            )
            assert (verdict == "pass") is (variant in ("fresh", "edge_plus"))
            if variant == "mistaken_start":
                assert first["verdict"] == "pass" and conditions["custody"] == "fail"
            original[first["verdict"]] += 1
            trusted[grade] += 1
            final[verdict] += 1
    assert checked == {(k, v) for k in expected for v in variants}
    assert original == {"pass": 1725, "fail": 1725, "unknown": 5175}
    assert final == {"pass": 1150, "fail": 2300, "unknown": 5175}
    return dict(
        records=len(checked),
        evidence=len(evidence),
        trials=counts,
        wire_first=original,
        starts=trusted,
        consistent_but_late_custody=trusted["fail"],
        first=final,
        actual_unknown=len(checked),
        input_sha256=inputs.hexdigest(),
    )
