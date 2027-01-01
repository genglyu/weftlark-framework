"""Enumerate feasible values independently, then score Rust Forecast 1 output."""

import hashlib
import json
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from fractions import Fraction
from itertools import product
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from weftlark.forecast import check

sys.path.pop(0)

MS = 1_000_000
URDF = (Path(__file__).resolve().parents[3] / "examples/methods/slide.urdf").read_bytes()
URDF_ID = hashlib.sha256(URDF).hexdigest()


def verify_tool():
    """Check this single-axis fixture, not URDF files in general."""
    root = ET.fromstring(URDF)
    (joint,) = root.findall("joint")
    assert joint.get("type") == "prismatic" and joint.find("axis").get("xyz") == "1 0 0"
    assert (
        joint.find("parent").get("link") == "base" and joint.find("child").get("link") == "tool"
    )
    assert joint.find("origin").attrib == dict(rpy="0 0 0", xyz="0 0 0")
    limits = joint.find("limit")
    assert Fraction(limits.get("lower")) == 0 and Fraction(limits.get("upper")) * 1000 == 200
    (collision,) = root.findall("./link[@name='tool']/collision")
    origin = collision.find("origin")
    assert origin.get("rpy") == "0 0 0"
    center, y, z = map(Fraction, origin.get("xyz").split())
    width, height, depth = map(Fraction, collision.find("geometry/box").get("size").split())
    assert y == z == center - width / 2 == 0 and height == depth == Fraction("0.020")
    assert 1000 * (center + width / 2) == 100


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def fixtures():
    cases = [(f, a, a + e) for f, a, e in product(range(92, 109), range(96, 105), (-1, 0, 1))]
    queue = list(product(((2, 2, 2), (2, 5, 8), (8, 8, 8)), range(5, 26)))
    suite = dict(cases=cases, queue=queue, shared_error=(106, 112, 111))
    assert digest(suite) == "67db0ce7fe3469be5a0620169c607a3074a37d8e53d5548ae3540f596dd0d591"
    return suite


def grade(limit, possible):
    answers = {x <= limit for x in possible}
    return "pass" if answers == {True} else "fail" if answers == {False} else "unknown"


def decisions(limit, detail):
    if isinstance(detail, int):
        coarse = grade(limit, range(96, 105))
        fine = grade(limit, range(detail - 1, detail + 2))
        first, second = "nominal", "gauge"
    else:
        coarse = grade(limit, (sum(seq) for seq in product(range(2, 9), repeat=len(detail))))
        fine = grade(limit, [sum(detail)])
        first, second = "count", "sum"
    if coarse == "unknown":
        return coarse, fine, [first, second], fine
    return coarse, fine, [first], coarse


def score(pairs):
    result = dict(correct=0, false_pass=0, false_fail=0, unknown=0)
    for g, yes in pairs:
        if g == "unknown":
            result["unknown"] += 1
        elif (g == "pass") == yes:
            result["correct"] += 1
        else:
            result["false_" + g] += 1
    assert sum(result.values()) == len(pairs)
    return result


def summarize(domain, observations, predictions):
    counts = defaultdict(set)
    grades = defaultdict(list)
    for key, actual in observations:
        counts[key].add(actual)
        low, high, _, chosen = predictions[key]
        if domain == "geometry":
            grades["point"].append(("pass" if key[0] >= 100 else "fail", actual))
        for policy, decision in (("coarse", low), ("staged", chosen), ("direct", high)):
            grades[policy].append((decision, actual))
    ambiguous = {k for k, answers in counts.items() if len(answers) > 1}
    assert ambiguous == {k for k in counts if predictions[k][3] == "unknown"}
    calls = sum(len(predictions[k][2]) == 2 for k in counts)
    repeats = sum(len(predictions[k][2]) == 2 for k, _ in observations)
    return dict(
        scored=len(observations),
        visible=len(counts),
        ambiguous=len(ambiguous),
        ambiguous_cases=sum(k in ambiguous for k, _ in observations),
        scores={name: score(table) for name, table in grades.items()},
        staged_calls=dict(first=len(counts), second=calls),
        second_if_per_case=repeats,
        assumed_ms=dict(staged=len(counts) + 4 * calls, direct=4 * len(counts)),
    )


def same_source(free, actual, gauge):
    # Two calculations share the same erroneous nominal length.
    endpoint = free - 100
    path = min(200 + free - (x + 100) for x in range(201))
    assert endpoint == path and endpoint >= 4 and actual > free
    assert abs(actual - gauge) <= 1
    return dict(
        free_mm=free,
        actual_mm=actual,
        gauge_mm=gauge,
        predicted_mm=[endpoint, path],
        true_mm=free - actual,
        gauge_only=grade(free, range(gauge - 1, gauge + 2)),
    )


def visible(snapshot):
    if "jobs_ms" in snapshot:
        assert set(snapshot) == {"jobs_ms", "limit_ms"}
        return snapshot["limit_ms"], tuple(snapshot["jobs_ms"])
    assert set(snapshot) == {"free_mm", "gauge_mm", "nominal_mm", "covered", "urdf"}
    assert snapshot["urdf"] == URDF_ID
    assert snapshot["nominal_mm"] == 100
    assert snapshot["covered"] is (snapshot["gauge_mm"] is not None)
    return snapshot["free_mm"], snapshot["gauge_mm"]


def audit(row, attempts, grade, reason, deadline, revised):
    assert row["attempts"] == attempts and row["grade"] == grade
    packet, recipe = row["packet"], row["recipe"]
    q, r = packet["query"], packet["reply"]
    limit, detail = visible(row["snapshot"])
    if isinstance(detail, tuple):
        label, profile = "serial_finish_ms", "serial_no_arrivals_service_2_to_8_v1"
        names, radii = ("count", "sum"), [0, 0]
        bands = [[2 * len(detail), 8 * len(detail)], [sum(detail)] * 2]
        upper = limit
    else:
        label, profile = "slide_clearance_mm", "rigid_monotone_fixed_tool_v1"
        names, radii = ("nominal", "gauge"), [4, 1] if detail is not None else [None, None]
        bands = [[limit - 100] * 2, [limit - (detail or 0)] * 2]
        upper = 2**31 - 1
    assert row["binding"] == dict(world="simulation", profile=profile, version=1)
    assert q["pin"] == digest(row["binding"]) and q["snapshot"] == digest(row["snapshot"])
    assert q["method"] == digest(recipe) and q["task"] == label and q["request"] == 0
    assert (q["goal"], q["generation"], q["run"]) == ("in_range", 1, "offline")
    assert q["issued_ns"] == "0" and q["until_ns"] == str(deadline * MS)
    assert q["jobs"] == [dict(branch="check", candidate="candidate", condition=profile)]
    assert recipe["accept"] == [0, upper] and recipe["reserve_ns"] == str(MS)
    domain = digest([label, profile])
    costs = (MS, 4 * MS)
    methods = [
        dict(algorithm=name, revision=1, domain=domain, radius=radii[i], cost_ns=str(costs[i]))
        for i, name in enumerate(names)
    ]
    first = int(revised and (isinstance(detail, tuple) or deadline == 6))
    assert recipe["methods"] == methods[first:]
    assert recipe["selector"] == ("preserve_fallback_v2" if revised else "coarse_first_v1")
    assert recipe["rule"] == "first_single_enclosing_bound_v1"
    job = digest(dict(query=digest(q), branch="check"))
    now, records = 0, []
    for name in attempts:
        i = names.index(name)
        end = now + costs[i]
        assert end + MS < deadline * MS
        records.append(
            dict(
                job=job,
                method=digest(methods[i]),
                started_ns=str(now),
                received_ns=str(end),
                band=bands[i],
            )
        )
        now = end
    skipped = []
    if reason == "Budget":
        skipped = [dict(method=digest(methods[1]), reason="InsufficientTime")]
    if detail is None:
        skipped = [dict(method=digest(m), reason="Unverified") for m in methods]
    trace = dict(job=job, reason=reason, records=records, skipped=skipped)
    assert row["trace"] == trace and packet["now_ns"] == str(now)
    assert r["predictions"] == [dict(branch="check", grade=grade, trace=digest(trace))]
    obsolete = reason == "Obsolete"
    assert r["query"] == digest(q) and packet["current"] == (None if obsolete else digest(q))
    choice = "candidate" if grade == "pass" else None
    assert r["choice"] == choice
    expected = dict(
        error="obsolete_forecast" if obsolete else None,
        stage=None if obsolete else "plan",
        hint=choice,
    )
    assert row["review"] == check(canonical(packet)) == expected


def run(binary, *args):
    # No observations, hidden states or labels are sent to the process.
    output = subprocess.check_output([binary, *args], stdin=subprocess.DEVNULL, timeout=20)
    return [json.loads(line) for line in output.splitlines()]


def validate(binary, expected_keys, revised):
    args = ["--revised"] if revised else []
    rows = run(binary, "--grid", *args)
    found = {}
    for row in rows:
        key = visible(row["snapshot"])
        assert key in expected_keys and key not in found
        coarse, fine, attempts, result = decisions(*key)
        if revised and isinstance(key[1], tuple):
            attempts = ["sum"]
        reason = {"pass": "Inside", "fail": "Outside", "unknown": "Unresolved"}[result]
        audit(row, attempts, result, reason, 7, revised)
        found[key] = coarse, fine, row["attempts"], row["grade"]
    assert found.keys() == expected_keys
    special = [
        ((106, 100), ["nominal"], "pass", "Inside", 7),
        ((102, 104), ["nominal", "gauge"], "fail", "Outside", 7),
        ((102, 102), ["nominal", "gauge"], "unknown", "Unresolved", 7),
        ((102, 104), ["nominal"], "unknown", "Budget", 6),
        ((106, 111), [], "unknown", "Obsolete", 7),
        ((106, None), [], "unknown", "Unresolved", 7),
        ((16, (2, 5, 8)), ["count", "sum"], "pass", "Inside", 7),
    ]
    if revised:
        special[3] = ((102, 104), ["gauge"], "fail", "Outside", 6)
        special[-1] = ((16, (2, 5, 8)), ["sum"], "pass", "Inside", 7)
    examples = run(binary, *args)
    for row, (key, *outcome) in zip(examples, special, strict=True):
        assert visible(row["snapshot"]) == key
        audit(row, *outcome, revised)
    return found, rows + examples


def cross_check(baseline, revised, reader):
    original = [row["packet"] for row in baseline + revised]
    stale, forced = [], []
    for old, new in zip(baseline, revised, strict=True):
        assert old["snapshot"] == new["snapshot"]
        a, b = old["packet"], new["packet"]
        assert a["query"]["method"] != b["query"]["method"]
        assert a["reply"]["query"] != b["reply"]["query"]
        assert digest(old["trace"]) != digest(new["trace"])
        if a["current"] is not None:
            stale.append(dict(a, current=b["current"]))
    for p in original:
        if p["current"] and p["reply"]["choice"] is None:
            forced.append(dict(p, reply=dict(p["reply"], choice="candidate")))
    assert all(check(canonical(p))["error"] == "obsolete_forecast" for p in stale)
    assert all(check(canonical(p))["error"] == "inadmissible" for p in forced)
    if reader:
        lines = [canonical(p) for p in original + stale + forced]
        output = subprocess.check_output([reader], input=b"\n".join(lines) + b"\n", timeout=20)
        assert list(map(json.loads, output.splitlines())) == list(map(check, lines))
    else:
        print(
            "No standalone Rust reader supplied. Extra cases ran in Python only.",
            file=sys.stderr,
        )
    return dict(
        outputs=len(original),
        stale_rejections=len(stale),
        distinct_stale=len({p["reply"]["query"] for p in stale}),
        forced_choices_rejected=len(forced),
    )


def main(binary, reader=None):
    verify_tool()
    suite = fixtures()
    geometry = [((f, g), f >= a) for f, a, g in suite["cases"]]
    queue = [((limit, jobs), sum(jobs) <= limit) for jobs, limit in suite["queue"]]
    keys = {key for key, _ in geometry + queue}
    first, baseline = validate(binary, keys, False)
    updated, revised = validate(binary, keys, True)
    assert all(first[key][3] == updated[key][3] for key in keys)
    assert first[104, 105][3] == "pass" and (104, 104, 105) in suite["cases"]
    result = dict(
        fixture=digest(suite),
        urdf=URDF_ID,
        geometry=summarize("geometry", geometry, first),
        queue=summarize("queue", queue, first),
        disjoint=same_source(*suite["shared_error"]),
        same_visible=same_source(104, 106, 105),
        regression=dict(
            same_grade=len(keys),
            queue_sum_only=sum(updated[key][2] == ["sum"] for key, _ in queue),
            short_deadline=[baseline[-4]["grade"], revised[-4]["grade"]],
        ),
        forecast=cross_check(baseline, revised, reader),
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) not in (2, 3):
        raise SystemExit(
            "python3 -IB check.py /path/to/method_choice [/path/to/weftlark-forecast]"
        )
    main(*sys.argv[1:])
