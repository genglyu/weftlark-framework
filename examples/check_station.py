"""Reconcile the frozen SLAM compound counterexamples. Only local replay adapters run."""

import csv
import hashlib
import io
import json
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

from examples.lifecycle_peer import identity, membership, unique, use
from weftlark.capability import resolve


class Archive:
    def __init__(self, root):
        self.root = root
        self.digests = {}

    def read(self, key):
        raw = (self.root / key).read_bytes()
        self.digests[key] = hashlib.sha256(raw).hexdigest()
        return raw.decode("utf-8")

    def csv(self, key):
        return list(csv.DictReader(io.StringIO(self.read("data/" + key + ".csv"))))

    def lines(self, key):
        return [
            json.loads(x, object_pairs_hook=unique)
            for x in self.read("data/" + key + ".jsonl").splitlines()
        ]

    def replay(self, folder, profile, target):
        tag = f"{folder}/{profile}"
        inputs, expected = self.lines(tag + "-inputs"), self.lines(tag + "-outputs")
        result = subprocess.check_output(
            [str((target / ("weftlark-" + profile)).resolve())],
            input="".join(json.dumps(x, separators=(",", ":")) + "\n" for x in inputs),
            text=True,
            timeout=90,
        )
        reader = {"use": use, "capability": resolve, "membership": membership}[profile]
        for i, (item, line, original) in enumerate(
            zip(inputs, result.splitlines(), expected, strict=True)
        ):
            local = json.loads(line, object_pairs_hook=unique)
            assert local == reader(item) == original, (tag, i)
        return inputs, expected


def continuity(a):
    config = json.loads(a.read("inputs/falsify.json"))
    assert config["step_ns"] == 5_000_000
    groups = defaultdict(Counter)
    cases = set()
    for row in a.csv("falsify/checks"):
        rule = row["rule"]
        token = (rule, row["key"])
        assert token not in cases
        cases.add(token)
        grant = row["permission_continues"] == "1"
        admitted = row["admit"] == "1"
        justified = grant and row["geometric_ok"] == "1"
        false = admitted and not justified
        assert false == (row["unjustified"] == "1")
        groups[rule].update(n=1, admitted=int(admitted), unjustified=int(false))
    assert len(cases) == 23600
    assert groups["unchanged_contract"] == dict(n=2360, admitted=420, unjustified=102)
    assert groups["just_endpoints"] == dict(n=7080, admitted=1158, unjustified=1158)
    assert all(
        groups[k]["unjustified"] == 0
        for k in ("continuity", "with_step_bound", "continuous_veto")
    )
    return dict(step_ns=config["step_ns"], observations=groups)


def paired(a):
    seen = {}
    results = defaultdict(Counter)
    by_phase = defaultdict(Counter)
    for event in a.lines("links/events"):
        if event["phase"] == "dock":
            continue
        key = event["phase"], event["rep"], event["fault"]
        policy = event["policy"]
        original = [
            (c["pings"], c["environment"], c["link"], c["ready_claim"], c["observations"][0])
            for c in event["channels"]
        ]
        pair, modes = seen.setdefault(key, (original, set()))
        assert pair == original and policy not in modes
        modes.add(policy)
        pulses = event["pulses"]
        assert len(event["roles"]) == 2
        assert set(event["confirmations"]) <= set(pulses) <= set(event["roles"])
        assert (len(pulses) == 1) == event["unilateral"]
        if policy == "latched":
            assert event["common"] == bool(pulses)
            if pulses:
                assert len(pulses) == 2 and len(set(pulses.values())) == 1
        counts = dict(
            n=1,
            single=int(len(pulses) == 1),
            single_after_ready=int(len(pulses) == 1 and event["ready_complete"]),
            joint=int(event["common"]),
            permitted=int(event["allow"]),
        )
        results[policy].update(counts)
        by_phase[event["phase"], policy].update(counts)
    assert len(seen) == 304
    assert all(modes == {"independent", "barrier", "latched"} for _, modes in seen.values())
    for row in a.csv("signals_audit/summary"):
        if row["phase"] == "dock":
            continue
        assert by_phase.pop((row["phase"], row["mode"])) == dict(
            n=int(row["trials"]),
            single=int(row["unilateral"]),
            single_after_ready=int(row["after_ready"]),
            joint=int(row["common"]),
            permitted=int(row["permitted"]),
        )
    assert not by_phase
    assert results["barrier"]["single_after_ready"] == 64
    assert results["latched"]["single"] == 0
    return results


def verify_links(a, target):
    caps, plans = a.replay("chain", "capability", target)
    records, members = a.replay("chain", "membership", target)
    histories, decisions = a.replay("chain", "use", target)
    assert (len(caps), len(records), len(histories)) == (290, 216, 380)
    payloads = json.loads(a.read("data/chain/payloads.json"), object_pairs_hook=unique)
    assert all(identity(v) == k for k, v in payloads.items())
    ports = a.csv("ports/comparisons")
    assert len(ports) == len(caps)
    station = set()
    for i, (port, answer) in enumerate(zip(ports, plans, strict=True)):
        assert i == int(port["key"]) and bool(answer["plan"]) == bool(int(port["resolved"]))
        if port["suite"] == "trace" and port["control"] == "latched":
            station.add(i)
    expected = {i for i in station if plans[i]["plan"]}
    linked = set()
    used = set()
    totals = Counter(trials=len(station), matched=len(expected))
    for ordinal, row in enumerate(a.csv("chain/links")):
        c, m, u = (int(row[k + "_index"]) for k in ("capability", "membership", "use"))
        assert m == 3 * ordinal and c in expected and c not in linked and u not in used
        linked.add(c)
        used.add(u)
        assert (ports[c]["label"], ports[c]["phase"]) == (row["run"], row["phase"])
        packet, base = records[m], members[m]
        (selection,) = [e["selection"] for e in packet["events"] if e["op"] == "bind"]
        h, r = histories[u], decisions[u]
        it = h["intent"]
        assert (
            row["capability"]
            == it["plan"]
            == selection["plan"]
            == plans[c]["plan_id"]
            == identity(plans[c]["plan"])
        )
        assert row["selection"] == it["membership"] == identity(selection)
        assert it["task"] == selection["job"] and it["run"] == packet["scope"]["run"]
        # This archive deliberately assigned 5 to both. Not a general identity.
        assert it["epoch"] == selection["members"][it["member"]]["incarnation"] == 5
        assert it["resource"] in selection["claims"]
        assert it["clock_epoch"] == packet["scope"]["clock_epoch"]
        assert row["intent"] == identity(it) == h["actual"]["intent"]
        assert row["at"] == h["first"]["at_ns"]
        assert base["results"][-1]["code"] == row["check"]
        assert row["first"] == r["first"]["reason"]
        assert row["signal"] == r["actual"]["reason"]
        bound = payloads[it["pin"]]
        signal = payloads[h["actual"]["proof"]]
        assert not bound["execution_authorized"] and bound["payload"]["plan"] == selection
        assert signal["no_equipment"] and signal["source"] == "simulator.only"
        assert (
            signal["grant"] == bound["payload"]["grant"] and signal["intent"] == row["intent"]
        )
        sent = bool(signal["trace"])
        assert sent == h["actual"]["written"] == (r["first"]["verdict"] == "pass")
        if sent:
            assert set(signal["trace"]) == set(selection["members"]) - {
                "time.observer",
                "station",
            }
            assert set(signal["trace"].values()) == {int(row["at"])}
        actual, extra = members[m + 1 : m + 3]
        assert actual["retiring"] == [it["task"]]
        assert actual["held"] == {k: it["task"] for k in selection["claims"]}
        if int(row["signal_drain"]):
            release = records[m + 1]["events"][-1]
            assert actual["results"][-1]["code"] == "incomplete"
            assert set(selection["members"]) - set(release["members"]) == {
                "time.observer",
                "station",
            }
            assert set(selection["claims"]) - set(release["claims"]) == {it["resource"]}
        assert int(row["complete_existing"]) == int(not actual["held"])
        assert int(row["hypothetical_clear"]) == int(not extra["held"])
        totals.update(
            pulses=int(sent),
            process_commit=int(row["command"]),
            confirmed=int(row["outcome"] == "pass"),
            drained=int(row["signal_drain"]),
            fully_released=int(not actual["held"]),
            counterfactual_release=int(not extra["held"]),
            retained=int(bool(actual["held"])),
        )
    assert linked == expected and len(station) == 76 and len(linked) == 72
    for item in a.csv("chain/perturbations"):
        i = int(item["index"])
        assert i not in used
        used.add(i)
        result = decisions[i]
        assert (
            item["first"] == result["first"]["reason"]
            and item["actual"] == result["actual"]["reason"]
        )
        assert item["supervision"] == ",".join(x["reason"] for x in result["watch"])
    assert used == set(range(len(histories)))
    return dict(catalogs=len(caps), membership=len(records), use=len(histories), linked=totals)


def check(root, target):
    a = Archive(root)
    cases, results = a.replay("point_use", "use", target)
    point = Counter()
    for i, (case, r, x) in enumerate(
        zip(cases, results, a.csv("point_use/cases"), strict=True)
    ):
        assert i == int(x["index"]) and r["first"]["reason"] == x["why"]
        assert r["first"]["verdict"] == x["check"]
        assert r["actual"]["state"] == x["actual"] == "unknown" and case["actual"] is None
        point.update([x["check"]])
    assert sum(point.values()) == 5310
    return dict(
        point=point,
        chain=verify_links(a, target),
        continuity=continuity(a),
        pairs=paired(a),
        sha256=a.digests,
        equipment_writes_observed=None,
    )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to check all evidence")
    print(json.dumps(check(Path(sys.argv[1]), Path(sys.argv[2])), sort_keys=True, indent=2))
