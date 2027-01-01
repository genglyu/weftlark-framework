"""Check the asynchronous reader using a fixed, synthetic SLAM archive."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

import archive
from archive import MS, canonical, digest
from projection import project

# Use only the pinned protocol's standalone predicates as an independent
# comparison. The external SLAM archive is data, never a Python module.
sys.path.insert(0, str(archive.BASE / "protocol"))
from checks.test_assistance import custody_ok, read_ok

sys.path.pop(0)


def review(exe, packets, save):
    # One whole record per experiment. These alternatives do not share a lease.
    batch = b"".join(canonical(packet) + b"\n" for packet in packets.values())
    output = subprocess.check_output([exe.resolve()], input=batch, timeout=60)
    answers = dict(zip(packets, map(json.loads, output.splitlines()), strict=True))
    withheld = Counter()
    for key, answer in answers.items():
        packet = packets[key]
        assert answer["error"] is None, key
        assert answer["action"] is None
        assert answer["channel"] == answer["admission"] == answer["outcome"] == "unknown"
        assert answer["read"] in ("pass", "unknown")
        assert (answer["read"] == "pass") == read_ok(packet["request"], packet["read"])
        assert (answer["custody"] == "pass") == custody_ok(packet)
        expected = digest(packet["read"]) if answer["read"] == "pass" else None
        assert answer["conclusion"] == expected
        if answer["read"] == "unknown":
            withheld.update(
                r
                for r in answer["reasons"]
                if r not in {"no_custody", "no_action", "no_outcome"}
            )
    normalized = b"".join(canonical(a) + b"\n" for a in answers.values())
    if save:
        save.mkdir()
        (save / "questions.jsonl").write_bytes(batch)
        (save / "answers.jsonl").write_bytes(normalized)
    return answers, dict(
        records=len(packets),
        questions_sha256=hashlib.sha256(batch).hexdigest(),
        answers_sha256=hashlib.sha256(normalized).hexdigest(),
        read=Counter(a["read"] for a in answers.values()),
        read_withheld=withheld,
        custody=Counter(a["custody"] for a in answers.values()),
    )


def no_receipts(packets):
    # Counterfactual: remove the assumed consumption and all downstream evidence.
    return {
        key: dict(packet, read=dict(packet["read"], used_ns=None, proof=None), custody=None)
        for key, packet in packets.items()
        if not key[2] and packet["custody"] is not None
    }


def score(timing, scores, packets, answers):
    assert answers.keys() == scores.keys()
    stats = defaultdict(Counter)
    held = Counter()
    occupancy = defaultdict(Counter)
    full = defaultdict(set)
    for key, answer in answers.items():
        arm, case, gap = key
        row = timing[arm, case]
        original = scores[key]
        occupancy["gaps" if gap else "base"].update(original["owner"].keys())
        assert (answer["read"] == "pass") is row["result"]
        assert answer["custody"] == ("pass" if original["whole"] else "unknown")
        if gap:
            normal = (arm, case, False)
            assert packets[normal]["read"] == packets[key]["read"]
            assert answers[normal]["conclusion"] == answer["conclusion"] is not None
            assert original["decision"] == "continuity_unknown"
            held[arm] += 1
            held["orders"] += original["orders"]
            continue
        accurate = row["geometry"] == "seen"
        timely = row["ready"] <= 270 * MS
        assert row["timely"] is timely
        start, end = row["check_start"], row["check_end"]
        assert end - start <= 2 * MS and row["checked"]
        if not accurate:
            reason = "pose"
        elif not timely:
            reason = "late_bundle"
        elif start + 2 * MS >= row["expiry"]:
            reason = "late_gate"
        else:
            reason = "usable"
        assert row["late_reason"] == reason
        assert row["result"] is (reason == "usable")
        current = stats[arm]
        current["trials"] += 1
        current["ready_in_time"] += timely
        current["geometry"] += accurate
        current["ready_and_geometry"] += timely and accurate
        current["no_answer_at_decision"] += packets[key]["read"] is None
        current[reason] += 1
        current["late_gate_but_finished_in_time"] += (
            reason == "late_gate" and end < row["expiry"]
        )
        current["orders"] += original["orders"]
        current["single_order_only"] += original["orders"] == 1
        current["whole_round"] += original["whole"]
        if original["whole"]:
            full[arm].add(case)
    assert sum(v["trials"] for v in stats.values()) == 512
    assert sum(v["no_answer_at_decision"] for v in stats.values()) == 9
    assert held == dict(pipelined=113, sleep=113, early_wakeup=117, orders=169)
    return dict(
        arms=stats,
        gaps=held,
        retained_resources=occupancy,
        paired_full_rounds={
            f"{a}_vs_{b}": dict(
                both=len(full[a] & full[b]),
                first_only=len(full[a] - full[b]),
                second_only=len(full[b] - full[a]),
                neither=128 - len(full[a] | full[b]),
            )
            for a, b in [("pipelined", "sleep"), ("sleep", "early_wakeup")]
        },
    )


def main():
    if not __debug__:
        raise SystemExit("Assertions are required. Disable -O, -OO or PYTHONOPTIMIZE.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("target", type=Path, help="release binaries directory")
    parser.add_argument("--save", type=Path, help="new directory for projected cases")
    args = parser.parse_args()
    root = args.archive
    if args.save and args.save.resolve().is_relative_to(root.resolve()):
        parser.error("the input archive is read-only")
    reports, history = archive.wire(root, args.target)
    timing = archive.timing(root, reports)
    packets = project(root, timing, archive.sources(root, reports))
    exe = args.target / "weftlark-assistance"
    answers, summary = review(exe, packets, args.save)
    removed, control = review(
        exe, no_receipts(packets), args.save / "control" if args.save else None
    )
    assert len(removed) == 343
    assert all(a["read"] == a["custody"] == "unknown" for a in removed.values())
    assert control["read_withheld"] == {"read_unconfirmed": 343}
    # Only the independent evaluator opens the downstream task outcomes.
    scores = archive.outcomes(root, reports, timing)
    result = dict(
        inputs_sha256=dict(index=archive.INDEX, portals=archive.PORTALS),
        wire=history,
        review=summary,
        without_receipts=control,
        evaluation=score(timing, scores, packets, answers),
    )
    print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
