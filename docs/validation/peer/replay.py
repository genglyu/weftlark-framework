"""Check offline twin-bay questions first, then score the frozen answers."""

from __future__ import annotations

import argparse
import gzip
import json
import math
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

from projection import (
    BAYS,
    BUNDLES,
    POSITIONS,
    canonical,
    digest,
    errors,
    project_archive,
    questions,
    sha,
)

SOURCE = "a42f60e50520056b0c6741627e53bcc29b19cc95f21512f17e895e25363c8dc8"
SCORES = "9f73c961c6ae114b3a89bcd8bbedbee76f86ab5d45a2feca5544413bde3e33f9"


def check_reply(bundle, view, station, shared, wire, reply):
    # The receiving side has a finite join of hypotheses. Check the actual
    # candidates, not just the number of accepted requests.
    q = json.loads(wire)["question"]
    assert reply["error"] is None and reply["question"] == digest(q)
    before = [name for name, p in zip(POSITIONS, bundle.options, strict=True) if p is not None]
    assert q["before"] == reply["before"] == before
    observation = bundle.views[view]
    anchor, edges = observation.anchor, observation.relative
    assert len(anchor) <= 1
    possible = {fit for place, fit in edges if place in anchor and fit in q["before"]}
    # Both statements are delivered, even when one reports an empty set.
    expected = sorted(possible)
    assert expected == reply["visual"]
    assert reply["shared_raw"] == []
    assert reply["shared_roots"] == (["tag.install"] if shared else [])
    opposed = bool(anchor) and BAYS[station] not in anchor
    narrow = not (opposed or shared) and len(possible) == 1
    status = "conflict" if opposed else "conditional" if narrow else "unknown"
    assert status == reply["status"]
    assert reply["selected"] == (expected[0] if narrow else None)
    assert reply["after"] == (expected if narrow else q["before"])
    assert bool(reply["reasons"]) == (not narrow)


def review(exe, archive, save):
    packets = questions(archive)
    inputs = list(packets.values())
    assert len(inputs) == 768 and len(set(inputs)) == 752

    def run(lines):
        records = b"\n".join(lines) + b"\n"
        output = subprocess.run(
            [exe.resolve()], input=records, stdout=subprocess.PIPE, check=True
        )
        return records, output.stdout.splitlines()

    raw, replies = run(inputs)
    # A fresh process gets the very same packets in the opposite order.
    assert replies == run(reversed(inputs))[1][::-1]
    answers = dict(zip(packets, map(json.loads, replies), strict=True))
    groups = defaultdict(Counter)
    for key, reply in answers.items():
        case, view, station, shared = key
        check_reply(archive[case], view, station, shared, packets[key], reply)
        group = ("paired" if view == station else "opposite") + (
            "_shared" if shared else "_disjoint"
        )
        groups[group][reply["status"]] += 1
    result = b"".join(canonical(a) + b"\n" for a in answers.values())
    if save:
        save.mkdir()
        (save / "questions.jsonl").write_bytes(raw)
        (save / "answers.jsonl").write_bytes(result)
    return answers, {
        "requests": len(inputs),
        "distinct_requests": len(set(inputs)),
        "questions_sha256": sha(raw),
        "answers_sha256": sha(result),
        "status": groups,
        "reverse_identical": len(replies),
        "first_request_sha256": sha(inputs[0]),
    }


def grade(position, truth):
    if position is None:
        return "unknown", None, None
    distance, angle = errors(position, truth)
    angle = math.degrees(angle)
    ok = distance <= 0.1 and angle <= 3
    return "correct" if ok else "wrong", distance, angle


def check_original(row, counts):
    for name, report in row["scores"].items():
        position = report["pose"]
        assert position is None or position in row["options"]
        score, distance, angle = grade(position, row["true"])
        if position is None:
            assert report["xy_m"] is report["angle_deg"] is None
        else:
            assert math.isclose(distance, report["xy_m"], abs_tol=1e-12)
            assert math.isclose(angle, report["angle_deg"], abs_tol=1e-10)
        assert report["correct"] is (score == "correct")
        counts[name][score] += 1


def score(root, archive, answers):
    # Open the evaluator's labels only after both independent runs finish.
    assert sha((root / "tools/twins.py").read_bytes()) == SOURCE
    records = (root / "data/twins/scores.jsonl").read_bytes()
    assert sha(records) == SCORES
    pairs = defaultdict(dict)
    original = defaultdict(Counter)
    for line in records.splitlines():
        row = json.loads(line)
        case, side = row["case"], row["side"]
        assert side not in pairs[case]
        pairs[case][side] = row
        check_original(row, original)
    assert (
        set(pairs) == set(archive) == {f"{s}-{t}" for s in range(20300, 20332) for t in "BCD"}
    )
    assert len(original) == 11 and all(c.total() == 192 for c in original.values())
    scored, coverage = defaultdict(Counter), Counter()
    example = {}
    for case, bundle in archive.items():
        left, right = (pairs[case][s] for s in ("left", "right"))
        assert {k for k in left if left[k] != right[k]} <= {"scores", "side", "true"}
        assert (left["target"], left["observer"]) == (bundle.target, bundle.observer)
        assert (
            left["local_bundle"] == bundle.receiver and tuple(left["options"]) == bundle.options
        )
        with gzip.open(root / f"data/twins/records/{case}.json.gz") as src:
            local = json.load(src)["poses_in_chamber"][bundle.target]
        for i, row in enumerate((left, right)):
            assert max(errors(row["true"], [local[0] + (12 * i - 6), *local[1:]])) <= 1e-12
            view = bundle.views[i]
            assert view.anchor in ([], [BAYS[i]])
            if not any(bundle.options):
                assert not view.relative
                coverage["no_prior"] += 1
            else:
                assert all(bundle.options) and len(view.relative) == 2
                coverage["complete" if view.anchor else "no_anchor"] += 1
            # Score a *single* accepted or withheld answer against both
            # worlds, without regenerating the input for the second truth.
            answer = answers[case, i, i, False]
            token = answer["selected"]
            position = None if token is None else bundle.options[POSITIONS.index(token)]
            for name, world in [("both", row), ("undeclared_common_error", (right, left)[i])]:
                assert position == world["scores"][name]["pose"]
                outcome, distance, _ = grade(position, world["true"])
                scored[name][outcome] += 1
                if case == "20300-B" and i == 0:
                    example.update(case=case, line=1, selected=token)
                    example[world["side"] + "_error_m"] = round(distance, 9)
            for shared, name in [(False, "swap_checked"), (True, "swap_same_source")]:
                witness = 1 - i if shared else i
                assert answers[case, 1 - i, witness, shared]["selected"] is None
                assert row["scores"][name]["pose"] is None
    assert scored["both"] == {"correct": 180, "unknown": 12}
    assert scored["undeclared_common_error"] == {"wrong": 180, "unknown": 12}
    assert coverage == {"complete": 180, "no_prior": 4, "no_anchor": 8}
    return {
        "pairs": len(pairs),
        "worlds": 2 * len(pairs),
        "coverage": coverage,
        "original_scores": original,
        "paired_answer_scores": scored,
        "counterexample": example,
    }


def main():
    if not __debug__:
        raise SystemExit("Assertions are required. Disable -O, -OO or PYTHONOPTIMIZE.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("exe", type=Path)
    parser.add_argument("--save", type=Path, help="new directory for the two JSONL streams")
    args = parser.parse_args()
    if args.save and args.save.resolve().is_relative_to(args.archive.resolve()):
        parser.error("the source archive is read-only")
    archive = project_archive(args.archive)
    answers, review_summary = review(args.exe, archive, args.save)
    summary = {
        "inputs_sha256": dict(twins_py=SOURCE, scores=SCORES, bundle_manifest=BUNDLES),
        "review": review_summary,
        "evaluation": score(args.archive, archive, answers),
    }
    print(json.dumps(summary, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
