"""Paired simulated placements with a learned success weight. See DESIGN.md."""

import argparse
from collections import Counter, defaultdict
from contextlib import ExitStack
import csv
import hashlib
import json
from pathlib import Path
import platform
from random import Random
from typing import NamedTuple

INITIAL = 32
BATCHES = 16
BRANCHES = ("S", "V", "SS", "SV", "VS", "VV")
PAIRS = ("V-S", "SV-VS", "SV-SS", "VV-VS", "VS-SS", "VV-SV")
HEADERS = {
    "tickets": "world,stage,batch,item,bias_s,bias_v,cost,scan_error,motor,gauge",
    "practice": "world,branch,batch,item,weight,estimate,scan,direct,measured,reading",
    "batches": ("world,branch,batch,weight,low_score,score,high_score,proposal,kept,"
                "scans,passed,ticks,other_passed,other_ticks"),
    "states": "world,branch,batch,weight,estimate",
    "probes": "world,item,bias,cost,scan_error,motor,gauge",
    "tests": "world,branch,batch,item,weight,scan,residual,ticks",
}


class Ticket(NamedTuple):
    bias: int
    cost: int
    scan_error: int
    motor: int
    gauge: int


def paired_batch(world, stage, batch):
    rng = Random(f"preference-v1/{world}/{stage}/{batch}")
    blocks = [-150, -50, 50, 150] * 2
    rng.shuffle(blocks)
    stable = [bias for bias in blocks for _ in range(8)]
    volatile = stable.copy()
    rng.shuffle(volatile)
    costs = list(range(1, 17)) * 4
    rng.shuffle(costs)
    for s, v, cost in zip(stable, volatile, costs, strict=True):
        noise = (rng.randint(-80, 80), rng.randint(-40, 40), rng.randint(-40, 40))
        yield Ticket(s, cost, *noise), Ticket(v, cost, *noise)


def schedule(world, stage, write, changes):
    queues = {"S": [], "V": []}
    for batch in range(1, BATCHES + 1):
        pairs = list(paired_batch(world, stage, batch))
        for item, (s, v) in enumerate(pairs, 1):
            write((world, stage, batch, item, s.bias, *v))
        for name, jobs in zip(queues, zip(*pairs), strict=True):
            queues[name].append(jobs)
    for name, batches in queues.items():
        biases = [job.bias for jobs in batches for job in jobs]
        changes[name] += sum(x != y for x, y in zip(biases, biases[1:]))
    return queues


def scan_first(weight, cost):
    return int(weight > 4 * cost)


def place(job, estimate, scan):
    """Read the jig sensor only after the choice. The simulator scores the landing."""
    command = -(job.bias + job.scan_error) if scan else -estimate
    residual = command + job.bias + job.motor
    return command, residual, 16 + scan * job.cost


def grade(residual):
    return int(abs(residual) <= 100)


def propose(weight, feedback):
    """Only completed practice pairs enter the local search."""
    choices = (max(0, weight - 4), weight, min(64, weight + 4))

    def score(candidate):
        return sum(scores[scan_first(candidate, cost)] for cost, scores in feedback)

    totals = tuple(map(score, choices))
    best = max(range(3), key=lambda i: (totals[i], choices[i] == weight, -choices[i]))
    return totals, choices[best]


def practice_batch(jobs, weight, estimate, key, write):
    feedback = []
    scans = passed = ticks = other_passed = other_ticks = 0
    for item, job in enumerate(jobs, 1):
        scan = scan_first(weight, job.cost)
        outcomes = (place(job, estimate, 0), place(job, estimate, 1))
        command, residual, duration = outcomes[scan]
        _, alternative, extra = outcomes[1 - scan]
        scans += scan
        passed += grade(residual)
        ticks += duration
        other_passed += grade(alternative)
        other_ticks += extra
        scores = tuple(32 * grade(r) - t for _, r, t in outcomes)
        feedback.append((job.cost, scores))
        reading = residual + job.gauge
        write((*key, item, weight, estimate, scan, outcomes[0][1], outcomes[1][1], reading))
        estimate = reading - command

    totals, proposal = propose(weight, feedback)
    assert totals[1] == 32 * passed - ticks
    counts = (scans, passed, ticks, other_passed, other_ticks)
    return estimate, totals, proposal, counts


def train(world, branch, batches, start, frozen, write, stats):
    name = "F" + branch if frozen else branch
    weight, estimate = start, 0
    snapshots = {0: weight}
    if not frozen:
        write["states"]((world, branch, 0, weight, estimate))
    for batch, jobs in enumerate(batches, 1):
        key = (world, name, batch)
        estimate, totals, proposal, counts = practice_batch(
            jobs, weight, estimate, key, write["practice"]
        )
        kept = weight if frozen else proposal
        write["batches"]((*key, weight, *totals, proposal, kept, *counts))
        scans, passed, ticks, other_passed, other_ticks = counts
        stats[name].update(scans=scans, passed=passed, ticks=ticks, score=totals[1],
                           other_passed=other_passed, other_ticks=other_ticks,
                           updates=int(kept != weight))
        weight = kept
        if not frozen:
            snapshots[batch] = weight
            write["states"]((*key, weight, estimate))
    return {BATCHES: weight} if frozen else snapshots


def histories(world, write, stats):
    learned, frozen = {}, {}
    for stage in (1, 2):
        queues = schedule(world, stage, write["tickets"], stats["bias_changes"][stage])
        for branch in BRANCHES:
            if len(branch) != stage:
                continue
            # Never carry calibration, observations, or trial outcomes across the boundary.
            start = INITIAL if stage == 1 else learned[branch[0]][BATCHES]
            jobs = queues[branch[-1]]
            learned[branch] = train(world, branch, jobs, start, False, write, stats["practice"])
            frozen["F" + branch] = train(world, branch, jobs, start, True, write, stats["practice"])
    controls = {
        "SWAP_S": {BATCHES: learned["V"][BATCHES]},
        "SWAP_V": {BATCHES: learned["S"][BATCHES]},
        "RESET_S": {BATCHES: INITIAL},
        "RESET_V": {BATCHES: INITIAL},
    }
    return learned | frozen | controls


def test(world, jobs, weights, write, profiles):
    results, by_weight = {}, {}
    for branch, checkpoints in weights.items():
        for batch, weight in checkpoints.items():
            rows = []
            for item, job in enumerate(jobs, 1):
                scan = scan_first(weight, job.cost)
                _, residual, ticks = place(job, 0, scan)
                write((world, branch, batch, item, weight, scan, residual, ticks))
                rows.append((scan, residual, ticks))
            assert by_weight.setdefault(weight, rows) == rows
            results[branch, batch] = rows
            scans = sum(r[0] for r in rows)
            passed = sum(grade(r[1]) for r in rows)
            ticks = sum(r[2] for r in rows)
            profiles[branch][batch].update(weight=weight, scans=scans, passed=passed,
                                           ticks=ticks, score=32 * passed - ticks)

    initial = results["S", 0]
    assert results["V", 0] == initial
    for branch in BRANCHES:
        assert results["F" + branch, BATCHES] == results[branch, 0]
        if len(branch) == 2:
            assert results[branch, 0] == results[branch[0], BATCHES]
        else:
            assert results["RESET_" + branch, BATCHES] == initial
            source = "V" if branch == "S" else "S"
            assert results["SWAP_" + branch, BATCHES] == results[source, BATCHES]
    return results


def compare(results, stats):
    scans = {key: sum(r[0] for r in rows) for key, rows in results.items()}
    for pair in PAIRS:
        left, right = pair.split("-")
        diff = scans[left, BATCHES] - scans[right, BATCHES]
        rows = list(zip(results[left, BATCHES], results[right, BATCHES], strict=True))
        stats["comparisons"][pair].update(
            positive=int(diff > 0), tied=int(diff == 0), negative=int(diff < 0), net_scans=diff,
            disagree=sum(a[0] != b[0] for a, b in rows),
            left_only=sum(grade(a[1]) > grade(b[1]) for a, b in rows),
            right_only=sum(grade(a[1]) < grade(b[1]) for a, b in rows),
        )
    separated = scans["V", BATCHES] > scans["S", BATCHES]
    for batch in range(BATCHES + 1):
        stats["reversals"][batch] += int(separated and scans["SV", batch] > scans["VS", batch])


def run(out, first, count):
    worlds = range(first, first + count)
    stats = dict(first=first, worlds=count, python=platform.python_version(),
                 bias_changes=defaultdict(Counter), practice=defaultdict(Counter),
                 profiles=defaultdict(lambda: defaultdict(Counter)),
                 comparisons=defaultdict(Counter), reversals=Counter())
    out.mkdir()
    with ExitStack() as files:
        write = {}
        for name, header in HEADERS.items():
            stream = files.enter_context((out / f"{name}.csv").open("w", newline="", encoding="utf-8"))
            write[name] = csv.writer(stream, lineterminator="\n").writerow
            write[name](header.split(","))
        # Generate the test panel only after ALL practice has ended.
        frozen = {world: histories(world, write, stats) for world in worlds}
        for world in worlds:
            jobs = [v for _, v in paired_batch(world, 3, 1)]
            for item, job in enumerate(jobs, 1):
                write["probes"]((world, item, *job))
            results = test(world, jobs, frozen[world], write["tests"], stats["profiles"])
            compare(results, stats)

    pairs = stats["comparisons"]
    initial = pairs["V-S"]
    stats["separation_supported"] = initial["positive"] * 2 > count and initial["net_scans"] > 0
    stats["reversal_supported"] = (
        stats["reversals"][BATCHES] * 2 > count
        and all(pairs[key]["net_scans"] > 0 for key in ("SV-VS", "SV-SS", "VV-VS"))
    )
    source = Path(__file__)
    paths = [source, source.with_name("DESIGN.md"), *(out / f"{name}.csv" for name in HEADERS)]
    stats["sha256"] = {}
    for path in paths:
        with path.open("rb") as stream:
            stats["sha256"][path.name] = hashlib.file_digest(stream, "sha256").hexdigest()
    (out / "summary.json").write_text(json.dumps(stats, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--first", type=int, default=814000)
    parser.add_argument("--count", type=int, default=96)
    args = parser.parse_args()
    if args.count <= 0 or not __debug__:
        parser.error("use a positive count and enable assertions")
    run(args.out, args.first, args.count)
