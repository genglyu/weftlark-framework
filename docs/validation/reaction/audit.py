"""Audit reaction evidence without importing the simulator. Run with python3 -IB."""

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path

MS = 1_000_000
STEP = 2 * MS
POSITIONS = [63400, 54800, 46200, 37600, 29000]
SCENES = [
    (h, x, f)
    for h, x in ((241, -2), (244, 0), (247, 2), (252, -2), (256, 0), (259, 2))
    for f in ("normal", "pulse")
]
# compute ms, transport ms, delay ms, consecutive samples
CASES = {f"compute_{c}": (c, 0, 100, 2) for c in (0, 60, 96, 98, 100, 120)}
CASES.update({f"transport_{t}": (0, t, 100, 2) for t in (60, 98, 120)})
CASES.update({f"split_{t}_{c}": (c, t, 100, 2) for t, c in ((60, 38), (60, 40), (98, 2))})
CASES.update({f"early_{e}": (0, 0, 100 - e, 2) for e in (20, 30)})
CASES["single_frame"] = (0, 0, 100, 1)
CASES.update({f"counterfactual_{d}": (100, 0, 100 + d, 2) for d in (2, 6, 10, 20)})


def require(condition, message):
    if not condition:
        raise ValueError(message)


def audit(directory):
    summary = json.loads((directory / "summary.json").read_text())
    totals = defaultdict(Counter)
    minima = {}
    seen = set()
    for line in (directory / "episodes.jsonl").read_text().splitlines():
        row = json.loads(line)
        label, index = row["variant"], row["index"]
        key = (label, index)
        require(
            label in CASES and type(index) is int and 0 <= index < len(SCENES) and key not in seen,
            f"invalid or duplicate {key}",
        )
        seen.add(key)
        c, t, delay, n = CASES[label]
        digest = row["evidence"]
        require(len(digest) == 64 and all(x in "0123456789abcdef" for x in digest), "bad digest")
        raw = (directory / "objects" / digest).read_bytes()
        require(hashlib.sha256(raw).hexdigest() == digest, f"{key}: evidence digest")
        e = json.loads(raw)
        v, timing = row["result"], row["timing"]
        require(e["result"] == v and e["timing"] == timing, f"{key}: row binding")
        s = v["scene"]
        require((s["height_mm"], s["x_mm"], s["fault"]) == SCENES[index], f"{key}: scene")
        require(
            v["program"] == dict(ray_mm=205, delay_ms=delay, consecutive=n, positions_um=POSITIONS),
            f"{key}: program",
        )

        first = trigger = dark = None
        streak = 0
        samples = e["samples"]
        require(
            [a for a, _, _ in samples] == list(range(0, len(samples) * STEP, STEP)),
            f"{key}: sample gaps",
        )
        require(all(b - a == t * MS and a % STEP == 0 for a, b, _ in samples), f"{key}: arrival")
        for sampled, received, value in samples:
            if value < 180:
                dark, streak = sampled, 0
            else:
                require(dark is not None, f"{key}: missing dark")
                if not streak:
                    first = sampled
                require(sampled - dark == (streak + 1) * STEP, f"{key}: sequence")
                streak += 1
                if streak == n:
                    trigger = sampled
                    break
        ready = None if trigger is None else trigger + (t + c) * MS
        require(
            timing
            == dict(
                first_sample_ns=first,
                trigger_sample_ns=trigger,
                first_received_ns=None if first is None else first + t * MS,
                trigger_received_ns=None if trigger is None else trigger + t * MS,
                scheduled_ready_ns=ready,
                ready_ns=ready,
                first_commit_ns=timing["first_commit_ns"],
            ),
            f"{key}: timing",
        )
        require(
            v["trigger_ns"] == trigger
            and v["start_ns"] == (None if trigger is None else first + delay * MS),
            f"{key}: trigger",
        )
        commits = [x for x in e["events"] if x["op"] == "commit"]
        acks = [x for x in e["events"] if x["op"] == "ack"]
        require(len(commits) == v["dispatches"] == len(acks) == v["receipts"], f"{key}: counts")
        if trigger is not None and first + delay * MS < ready:
            require(not commits and "late_trigger" in v["requests"], f"{key}: late write")
        elif trigger is not None:
            require(len(commits) == 5, f"{key}: missing timely stroke")
        else:
            require(not commits, f"{key}: write without trigger")
        if commits:
            due = first + delay * MS
            require(
                ready is not None and due >= ready and timing["first_commit_ns"] == due,
                f"{key}: readiness",
            )
            require(
                [x["now"] for x in commits] == [due + i * STEP for i in range(5)]
                and [x["values"] for x in commits] == [[-p, p] for p in POSITIONS],
                f"{key}: stroke",
            )
            require([x["seq"] for x in commits] == [x["seq"] for x in acks], f"{key}: ack")
        else:
            require(timing["first_commit_ns"] is None, f"{key}: empty stroke")

        require(
            [t for t, _ in e["truth"]] == list(range(STEP, 322 * MS + 1, STEP)),
            f"{key}: trajectory gaps",
        )
        tail = [(t, p) for t, p in e["truth"] if t >= 280 * MS]
        require(len(tail) >= 2, f"{key}: truth missing")
        held = (
            all(abs(x) < 0.02 and abs(y) < 0.02 and 0.063 < z < 0.075 for _, (x, y, z) in tail)
            and max(abs(p[2] - q[2]) * 1e9 / (b - a) for (a, p), (b, q) in zip(tail, tail[1:]))
            < 0.08
        )
        require(held == v["truth"], f"{key}: physical score")
        margin = None
        if commits:
            zs = [
                p[2] * 1000
                for t, p in e["truth"]
                if commits[0]["now"] <= t <= commits[-1]["now"] + STEP
            ]
            margin = round(min(min(zs) - 69, 126 - max(zs)), 3)
        require(margin == v["clearance_mm"], f"{key}: clearance")

        checks, initial, final = e["checks"], e["initial"], e["final"]
        if (
            not initial
            or initial[0]
            or [t for t, _ in checks] != list(range(280 * MS, 320 * MS + 1, STEP))
            or any(x is None for _, x in checks)
        ):
            history = "unknown"
        elif not all(x[0] for _, x in checks):
            history = "fail"
        else:
            values = [x[1] for _, x in checks] + [final[1]]
            history = (
                "pass"
                if all(29000 <= x <= 34000 for x in values)
                and all((abs(a - b) + 50) * 1000 < 0.08 * STEP for a, b in zip(values, values[1:]))
                else "fail"
            )
        verifies = [x for x in e["events"] if x["op"] == "verify"]
        ledges = e["ledges"]
        stopped = (
            [t for t, _ in ledges] == [318 * MS, 320 * MS, 322 * MS]
            and all(
                v is not None
                and len(v) == 4
                and all(
                    type(x) is int and 28998 <= (-1 if i < 2 else 1) * x <= 72002
                    for i, x in enumerate(v)
                )
                for _, v in ledges
            )
            and all(v == ledges[0][1] for _, v in ledges[1:])
        )
        require(stopped, f"{key}: unproven stop")
        effects = [x for x in e["events"] if x["op"] == "effect"]
        require(
            len(effects) == 1
            and effects[0]["exited"] is True
            and effects[0]["now"] == effects[0]["sampled_ns"] == 322 * MS
            and effects[0]["error_ns"] == 0,
            f"{key}: exit effect",
        )
        target = (
            "unknown" if history == "unknown" or final is None else ("pass" if final[0] else "fail")
        )
        require(len(verifies) == bool(commits), f"{key}: verification presence")
        if verifies:
            proof = verifies[0]
            require(
                proof["history"] == history
                and proof["target"] == target
                and proof["constraints"] == "pass",
                f"{key}: witness",
            )
        # The fixture has passing constraints. Without a stroke no verification is issued.
        grade = "unknown"
        if commits:
            evidence = (target, "pass", history)
            if "fail" in evidence:
                grade = "failure"
            elif all(value == "pass" for value in evidence):
                grade = "success"
        exits = [x for x in e["events"] if x["op"] == "exit"]
        require(len(exits) == 1 and exits[0]["outcome"] == v["grade"] == grade, f"{key}: exit")
        require(v["false_release"] == (v["grade"] == "success" and not held), f"{key}: release")
        acceptable = (
            held
            and v["grade"] == "success"
            and not v["requests"]
            and len(commits) == 5
            and margin is not None
            and margin >= 3
        )
        require(row["acceptable"] == acceptable, f"{key}: 3 mm criterion")
        ct = totals[label]
        for field, amount in dict(
            scenes=1,
            physical_held=held,
            independent_success=v["grade"] == "success",
            plan_acceptable=acceptable,
            failed=v["grade"] == "failure",
            unknown=v["grade"] == "unknown",
            false_release=v["false_release"],
        ).items():
            ct[field] += amount
        for field in ("dispatches", "receipts", "attention", "reads"):
            ct[field] += v[field]
        if margin is not None:
            minima[label] = min(minima.get(label, margin), margin)
    # This fixture uses all 12 scenes in each variant, including counterfactuals.
    require(seen == {(label, i) for label in CASES for i in range(len(SCENES))}, "missing scenes")
    rebuilt = {label: dict(ct, min_clearance_mm=minima.get(label)) for label, ct in totals.items()}
    require(rebuilt == summary["variants"], "summary mismatch")
    print(f"PASS: {len(seen)} episodes, {len(totals)} variants; evidence and summary agree")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    audit(parser.parse_args().directory)
