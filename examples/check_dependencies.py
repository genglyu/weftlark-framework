"""Check the pinned, synthetic SLAM dependency archive without running its code."""

import argparse
import csv
import hashlib
import json
import subprocess
from collections import Counter
from itertools import islice
from pathlib import Path

from examples.lifecycle_peer import identity, membership, unique, use
from examples.shared_dependencies import bindings, run, sample, withdraw
from weftlark.capability import resolve

LAYOUTS = ("private", "zoned", "one")
METHODS = ("directory", "selected", "plant", "unknown")
INPUTS = "d2c8c5875bdd296fabfd9f0d9f2a67666e2763b7ca9bc98e9c3005bc8c1cda69"


def rows(path):
    with path.open(encoding="utf8", newline="") as f:
        yield from csv.DictReader(f)


def lines(path):
    with path.open(encoding="utf8") as f:
        for line in f:
            yield json.loads(line, object_pairs_hook=unique)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        while data := f.read(1024 * 1024):
            h.update(data)
    return h.hexdigest()


def compare(root, target, profile, peer, batch):
    """Bound memory use. Each input line is a complete, independent history."""
    source = lines(root / (profile + "-inputs.jsonl"))
    saved = lines(root / (profile + "-outputs.jsonl"))
    while packets := list(islice(source, batch)):
        payload = "".join(json.dumps(x, separators=(",", ":")) + "\n" for x in packets)
        replies = subprocess.check_output(
            [str((target / ("weftlark-" + profile)).resolve())],
            input=payload,
            text=True,
            timeout=60,
        )
        for packet, text in zip(packets, replies.splitlines(), strict=True):
            output = json.loads(text, object_pairs_hook=unique)
            assert output == next(saved) == peer(packet)
            yield packet, output
    assert next(saved, None) is None


def sources(root):
    data = root / "data/dependency"
    files = [
        root / "inputs/dependency.json",
        root / "data/dependency_audit/checks.json",
        root / "data/dependency_audit/events.csv",
        data / "points.csv",
    ]
    files += [data / f"{name}-{part}.jsonl" for name in LAYOUTS for part in ("site", "host")]
    files += [
        data / f"{name}-{part}.jsonl"
        for name in ("use", "capability", "membership")
        for part in ("inputs", "outputs")
    ]
    checksums = {str(path.relative_to(root)): digest(path) for path in files}
    if identity(checksums) != INPUTS:
        raise ValueError("dependency audit inputs changed")
    return checksums


def replay(target, site, bound, case, baseline):
    source = case["which"]
    arrived = None if case["notice"] is None else int(case["notice"])
    scheduled = []
    for u, b, observation in zip(site["units"], bound, case["samples"], strict=True):
        # Separate, synchronous, latched health signals in this particular simulation.
        scheduled.append(sample(b, "interlock", site["start"], u["point"], observation))
    if arrived is not None:
        scheduled.append(withdraw(source, arrived))
    scheduled.sort(key=lambda e: (int(e["at_ns"]), e["op"] == "check"))
    output = run(target / "shared-dependencies", site, 5, bound, scheduled)
    assert output["retired_at_notice"] == (baseline["departed"] or {"retired": []})["retired"]
    assert output["retired_at_timeout"] == baseline["timeout"]["retired"]
    assert len(output["held"]) == baseline["retained"] == 192
    return output


def clock_path(binding):
    """Follow the ports on the selected clock and feed slots, regardless of member names."""
    route = binding["route"]
    ports = {r["provider"]: r for r in route}
    station = route[0]
    reader = ports[station["requires"]["clock"]]
    origin = ports[reader["requires"]["feed"]]
    return [dict(provider=r["provider"], member=r["member"]) for r in (station, reader, origin)]


def check_roster(pair, case, expected):
    """Align each recorded directory result with the exact job and selection."""
    history, decision = pair
    events = history["events"]
    assert [e["selection"] for e in events if e["op"] == "bind"] == expected
    leaves = [(e["at_ns"], e["member"]) for e in events if e["op"] == "leave"]
    assert leaves == ([] if case["notice"] is None else [(case["notice"], case["which"])])
    pins = {s["job"]: identity(s) for s in expected}
    answers = {}
    for event, result in zip(events, decision["results"], strict=True):
        if event["op"] == "check":
            job = event["job"]
            assert job not in answers and event["pin"] == pins[job]
            answers[job] = event["at_ns"], result["code"]
    assert answers.keys() == pins.keys()
    return answers


def check(root, target, trace=None):
    checksums = sources(root)
    data = root / "data/dependency"
    frozen = root / "data/dependency_audit"
    plan = json.loads((root / "inputs/dependency.json").read_text())
    assert plan["cells"] == 64 and plan["site"] == 1 and plan["group"] == 4
    points, records = rows(data / "points.csv"), rows(frozen / "events.csv")
    catalogs = compare(data, target, "capability", resolve, 32)
    histories = compare(data, target, "membership", membership, 4)
    uses = compare(data, target, "use", use, 256)
    totals, results, times = Counter(), [], None
    decisions, fanout = Counter(), {}

    for layout in LAYOUTS:
        (site,) = lines(data / (layout + "-site.jsonl"))
        bound = bindings(site, 5)
        instants = [int(u["point"]) for u in site["units"]]
        assert len(set(instants)) == len(bound) == 64
        if times is None:
            times = instants
        assert instants == times
        paths = [clock_path(b) for b in bound]
        assert len({p[1]["member"] for p in paths}) == 64
        upstream = Counter(p[2]["member"] for p in paths)
        assert len(set(upstream.values())) == 1
        fanout[layout] = dict(sources=len(upstream), users_per_source=max(upstream.values()))
        roster = [b["selection"] for b in bound]
        # Only for the negative control. Do not send this truncated list to Host.
        partial = [
            dict(s, members={m: v for m, v in s["members"].items() if m != path[2]["member"]})
            for s, path in zip(roster, paths, strict=True)
        ]
        for b, unit in zip(bound, site["units"], strict=True):
            packet, reply = next(catalogs)
            assert packet == unit["request"] and reply["plan"] == b["plan"] == unit["resolved"]
            assert len(b["route"]) == 11 and len(b["selection"]["members"]) == 5
            assert int(unit["point"]) == max(unit["votes"]["arrivals"].values()) + 200_000
            totals.update(checked_graphs=1)

        runs = lines(data / (layout + "-host.jsonl"))
        for case, baseline in zip(site["cases"], runs, strict=True):
            k = len(results)
            loss = int(case["time"])
            delay = None if case["lag"] == "silent" else int(case["lag"])
            assert loss == times[1] + int(case["kind"] == "reference_later")
            assert case["notice"] == (None if delay is None else str(loss + delay))
            assert roster == baseline["selections"]
            full, omitted = next(histories), next(histories)
            for history, decision in (full, omitted):
                totals.update(replayed_events=len(history["events"]))
                assert len(decision["retiring"]) == 64 and decision["held"] == full[1]["held"]
            directory = check_roster(full, case, roster)
            shortened = check_roster(omitted, case, partial)
            output = replay(target, site, bound, case, baseline)
            assert output["held"] == full[1]["held"]
            relevant = [case["which"] in item["members"] for item in roster]
            stats = dict(
                case=k,
                layout=layout,
                loss=case["kind"],
                lag=case["lag"],
                affected=sum(relevant),
                earlier=0,
                blocked=0,
                stale=0,
                global_extra=0,
                manually_omitted=0,
                claims_held=len(output["held"]),
            )
            for answer, lookup in zip(output["checks"], baseline["lookups"], strict=True):
                i = lookup["unit"]
                row = next(points)
                point = int(answer["last_block_ns"])
                assert point == int(lookup["time"]) == times[i] == int(row["point"])
                assert int(row["case"]) == k and int(row["unit"]) == i
                assert answer["job"] == roster[i]["job"]
                assert answer["access"] == lookup["access"]["code"]
                assert directory[answer["job"]] == (str(point), answer["access"])
                when, status = shortened[answer["job"]]
                assert when == str(point) and (status == "ok") == int(row["omitted"])
                affected = relevant[i] and point >= loss
                accessible = answer["access"] == "ok"
                assert accessible == (
                    not (affected and delay is not None and point >= loss + delay)
                )
                assert case["samples"][i] == ([case["which"]] if point >= loss else [])
                assert answer["decision"] == ("fail" if affected else "pass")
                if accessible:
                    failed = {
                        r["provider"]
                        for r in bound[i]["route"]
                        if r["member"] == case["which"] and affected
                    }
                    assert answer["veto"] == dict.fromkeys(failed, "fail")
                assert int(row["ref"]) == (not affected)
                stats["earlier"] += relevant[i] and point < loss
                stats["blocked"] += affected
                stats["stale"] += affected and accessible
                stats["global_extra"] += point >= loss and not relevant[i]
                stats["manually_omitted"] += not accessible and status == "ok"
                decisions[answer["access"] + "/" + answer["decision"]] += 1
                for method in METHODS:
                    packet, result = next(uses)
                    assert packet["intent"]["membership"] == bound[i]["pin"]
                    assert packet["intent"]["plan"] == roster[i]["plan"]
                    assert packet["intent"]["task"] == answer["job"]
                    assert packet["first"]["at_ns"] == str(point)
                    assert packet["first"]["bound_ns"] == "0"
                    assert (method != "directory") == (
                        "live" in packet["intent"]["requirements"]
                    )
                    if method != "directory":
                        assert (
                            packet["intent"]["requirements"]["live"]["source"]
                            == "uninterrupted." + method
                        )
                    assert packet["actual"] is None
                    assert result["actual"] == dict(state="unknown", reason="unobserved")
                    ok = result["first"]["verdict"] == "pass"
                    assert (
                        ok
                        == int(row[method])
                        == dict(
                            directory=accessible,
                            selected=not affected,
                            plant=point < loss,
                            unknown=False,
                        )[method]
                    )
                    totals.update(point_reports=1)
                totals.update(choices=1, same_ns=int(point == loss))
                if trace:
                    event = dict(
                        case=k,
                        layout=layout,
                        cause=case["which"],
                        occurred_ns=str(loss),
                        detected_ns=None,
                        registered_ns=case["notice"],
                        selection=bound[i]["pin"],
                        clock_path=paths[i],
                        **answer,
                    )
                    print(json.dumps(event, sort_keys=True), file=trace)
            assert {key: str(v) for key, v in stats.items()} == next(records)
            totals.update(native_runs=1, claims_held=len(output["held"]))
            results.append(stats)
    assert all(next(it, None) is None for it in (points, records, catalogs, histories, uses))
    totals.update(
        at=times[1],
        earliest=min(times),
        latest=max(times),
        prior=sum(t < times[1] for t in times),
    )
    assert totals == json.loads((frozen / "checks.json").read_text())
    # Counterfactual only. At equal timestamps registration runs before access.
    exposure = {
        str(lag): sum(0 <= t - times[1] < lag for t in times)
        for lag in (0, 1, 100_000, 500_000, 1_000_000, 1_500_000, 2_000_000, 4_000_000)
    }
    assert exposure["1500000"] == results[31]["stale"]
    return dict(
        sha256=checksums,
        checks=dict(totals),
        access_and_decision=dict(decisions),
        clock_sources=fanout,
        hypothetical_shared_misses_by_lag_ns=exposure,
        cases=results,
        equipment_writes_observed=None,
        management_detection_ns=None,
    )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--trace", type=Path)
    args = parser.parse_args()
    if args.trace:
        with args.trace.open("x", encoding="utf-8") as f:
            report = check(args.archive, args.target, f)
    else:
        report = check(args.archive, args.target)
    print(json.dumps(report, indent=2, sort_keys=True))
