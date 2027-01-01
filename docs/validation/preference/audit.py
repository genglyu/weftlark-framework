"""Replay the paired simulation from its raw records. See REVIEW-PLAN.md."""

import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from contextlib import ExitStack
from fractions import Fraction
from pathlib import Path
from random import Random
from typing import NamedTuple

BRANCHES = ("S", "V", "SS", "SV", "VS", "VV")
COMPARISONS = ("V-S", "SV-VS", "SV-SS", "VV-VS", "VS-SS", "VV-SV")
HEADERS = {
    "tickets": "world,stage,batch,item,bias_s,bias_v,cost,scan_error,motor,gauge",
    "practice": "world,branch,batch,item,weight,estimate,scan,direct,measured,reading",
    "batches": ("world,branch,batch,weight,low_score,score,high_score,proposal,kept,"
                "scans,passed,ticks,other_passed,other_ticks"),
    "states": "world,branch,batch,weight,estimate",
    "probes": "world,item,bias,cost,scan_error,motor,gauge",
    "tests": "world,branch,batch,item,weight,scan,residual,ticks",
}


def match(rows, *expected):
    actual = next(rows, None)
    check(actual == list(map(str, expected)), (rows.line_num, actual, expected))


def check(condition, location):
    if not condition:
        raise ValueError(f"inconsistent evidence at {location}")


def unique(pairs):
    result = dict(pairs)
    check(len(result) == len(pairs), "duplicate JSON key")
    return result


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def same(actual, expected, location):
    # Reject even boolean vs integer substitutions in a nested summary.
    check(json.dumps(actual, sort_keys=True, allow_nan=False)
          == json.dumps(expected, sort_keys=True, allow_nan=False), location)


def belief_policy():
    """Keep the reward fixed at 32. Learn the assumed increase in success probability."""
    choices = {}
    for w in range(65):
        d = Fraction(w, 128)
        choices[d] = set()
        for cost in range(1, 17):
            scan = 32 * d > cost
            check(scan == (w > 4 * cost), ("equivalence", w, cost))
            if scan:
                choices[d].add(cost)
    return choices


SCANS = belief_policy()


def update(belief, feedback):
    """Compare marginal utility by price, using only the two paid outcomes."""
    baseline = 0
    advantages = Counter()
    for cost, direct_ok, scan_ok in feedback:
        baseline += 32 * direct_ok - 16
        advantages[cost] += 32 * (scan_ok - direct_ok) - cost
    scores = {}
    # Evaluate incumbent first, then lower, then higher. Exact ties keep that order.
    for delta in (0, -1, 1):
        candidate = belief + Fraction(delta, 32)
        if 0 <= candidate <= Fraction(1, 2):
            scores[candidate] = baseline + sum(advantages[c] for c in SCANS[candidate])
    return max(scores, key=scores.get), scores


def draw(world, stage, batch):
    """Regenerate exogenous inputs before reading the records of either learner."""
    rng = Random(f"preference-v1/{world}/{stage}/{batch}")
    blocks = [-150, -50, 50, 150] * 2
    rng.shuffle(blocks)
    stable = [x for x in blocks for _ in range(8)]
    variable = stable[:]
    rng.shuffle(variable)
    prices = [*range(1, 17)] * 4
    rng.shuffle(prices)
    for a, b, cost in zip(stable, variable, prices, strict=True):
        yield a, b, cost, rng.randrange(-80, 81), rng.randrange(-40, 41), rng.randrange(-40, 41)


def orders(world, table, changes):
    data = {}
    for stage in (1, 2):
        last = {"S": None, "V": None}
        for batch in range(1, 17):
            panel = {"S": [], "V": []}
            for i, (s, v, *terms) in enumerate(draw(world, stage, batch), 1):
                match(table, world, stage, batch, i, s, v, *terms)
                for label, bias in (("S", s), ("V", v)):
                    panel[label].append((bias, *terms))
                    if last[label] is not None:
                        changes[str(stage)][label] += bias != last[label]
                    last[label] = bias
            data[stage, batch] = panel
    return data


def practice(world, branch, start, data, tables, total):
    frozen = branch.startswith("F")
    stage = len(branch.removeprefix("F"))
    estimate = 0
    path = [start]
    if not frozen:
        match(tables["states"], world, branch, 0, int(start * 128), estimate)
    for batch in range(1, 17):
        key = world, branch, batch
        d = path[-1]
        w = int(128 * d)
        feedback = []
        scans = passed = ticks = other_passed = other_ticks = 0
        for i, (bias, cost, m, e, g) in enumerate(data[stage, batch][branch[-1]], 1):
            scan = cost in SCANS[d]
            direct, measured = bias + e - estimate, e - m
            reading = (measured if scan else direct) + g
            match(tables["practice"], *key, i, w, estimate, int(scan), direct, measured, reading)
            direct_ok, scan_ok = abs(direct) <= 100, abs(measured) <= 100
            feedback.append((cost, direct_ok, scan_ok))
            scans += scan
            passed += scan_ok if scan else direct_ok
            other_passed += direct_ok if scan else scan_ok
            ticks += 16 + cost * scan
            other_ticks += 16 + cost * (not scan)
            # This identity makes the two paid trajectories comparable at the next step.
            command = -(bias + m) if scan else -estimate
            estimate = reading - command
            check(estimate == bias + e + g, (*key, i, "calibration"))
        proposal, scores = update(d, feedback)
        kept = d if frozen else proposal
        low, high = min(scores), max(scores)
        match(tables["batches"], *key, w, scores[low], scores[d], scores[high],
              int(128 * proposal), int(128 * kept), scans, passed, ticks, other_passed, other_ticks)
        check(scores[d] == 32 * passed - ticks and ticks + other_ticks == 2592, key)
        total.update(scans=scans, passed=passed, ticks=ticks, score=scores[d],
                     other_passed=other_passed, other_ticks=other_ticks, updates=d != kept)
        path.append(kept)
        if not frozen:
            match(tables["states"], *key, int(128 * kept), estimate)
    return path


class Probe(NamedTuple):
    weight: int
    scanned: set
    passed: set
    ticks: int


def evaluate(world, paths, tables, profiles):
    tasks = [(v, c, m, e, g) for _, v, c, m, e, g in draw(world, 3, 1)]
    for i, task in enumerate(tasks, 1):
        match(tables["probes"], world, i, *task)
    # Provenance is intentionally absent from each per-weight policy calculation.
    policies = {}
    for d in {point for path in paths.values() for point in path}:
        rows = []
        scanned, passed = set(), set()
        for i, (bias, cost, m, e, _) in enumerate(tasks, 1):
            do_scan = cost in SCANS[d]
            residual = e - m if do_scan else e + bias
            rows.append((i, int(d * 128), int(do_scan), residual, 16 + do_scan * cost))
            if do_scan:
                scanned.add(i)
            if abs(residual) <= 100:
                passed.add(i)
        policies[d] = rows, Probe(int(128 * d), scanned, passed, sum(row[-1] for row in rows))

    results = {}
    for name in (*BRANCHES, *("F" + arm for arm in BRANCHES),
                 "SWAP_S", "SWAP_V", "RESET_S", "RESET_V"):
        if name.startswith("SWAP"):
            source = "V" if name.endswith("S") else "S"
            sequence = [(16, paths[source][-1])]
        elif name.startswith("RESET"):
            sequence = [(16, Fraction(1, 4))]
        elif name.startswith("F"):
            sequence = [(16, paths[name][0])]
        else:
            sequence = enumerate(paths[name])
        for b, d in sequence:
            rows, probe = policies[d]
            for row in rows:
                match(tables["tests"], world, name, b, *row)
            results[name, b] = probe
            profiles[name][str(b)].update(weight=probe.weight, scans=len(probe.scanned),
                                          passed=len(probe.passed), ticks=probe.ticks,
                                          score=32 * len(probe.passed) - probe.ticks)
    return tasks, results


def compare(world, tasks, results, comparisons, detail, examples):
    for name in COMPARISONS:
        a, b = name.split("-")
        left, right = results[a, 16], results[b, 16]
        delta = len(left.scanned) - len(right.scanned)
        changed = left.scanned ^ right.scanned
        comparisons[name].update(positive=int(delta > 0), tied=int(delta == 0),
                                 negative=int(delta < 0), net_scans=delta, disagree=len(changed),
                                 left_only=len(left.passed - right.passed),
                                 right_only=len(right.passed - left.passed))
        detail[name].update(worlds_with_different_choices=int(bool(changed)),
                            different_weight_only=int(not changed and left.weight != right.weight),
                            weight_delta=left.weight - right.weight,
                            pass_delta=len(left.passed) - len(right.passed),
                            ticks_delta=left.ticks - right.ticks)
        for i in sorted(changed):
            bias, price, m, e, _ = tasks[i - 1]
            direct, measured = bias + e, e - m
            label = {(True, True): "both_pass", (False, True): "scan_saves",
                     (True, False): "scan_loses", (False, False): "both_fail"}[
                         abs(direct) <= 100, abs(measured) <= 100]
            detail[name][label] += 1
            if name == "V-S" and label not in examples:
                examples[label] = dict(world=world, item=i, cost=price, direct=direct, measured=measured,
                                       weights={a: left.weight, b: right.weight},
                                       scanned_by=a if i in left.scanned else b)


def reversal(results, reversals, timing):
    if len(results["V", 16].scanned) <= len(results["S", 16].scanned):
        return
    strict = [len(results["SV", n].scanned) > len(results["VS", n].scanned) for n in range(17)]
    for n, is_reversed in enumerate(strict):
        reversals[str(n)] += is_reversed
    first = next((n for n, value in enumerate(strict) if value), None)
    last_failure = max(n for n, value in enumerate(strict) if not value)
    timing["first"][str(first) if first is not None else "never"] += 1
    timing["through_16"][str(last_failure + 1) if last_failure < 16 else "never"] += 1


def replay(folder):
    summary = json.loads((folder / "summary.json").read_text(), object_pairs_hook=unique)
    first, count = summary["first"], summary["worlds"]
    check(type(first) is type(count) is int and count > 0, "world range")
    sources = [Path(__file__).with_name(name) for name in ("trial.py", "DESIGN.md")]
    files = {name: folder / (name + ".csv") for name in HEADERS}
    hashes = {f.name: digest(f) for f in [*files.values(), *sources]}
    same(summary["sha256"], hashes, "file digests")

    training = defaultdict(Counter)
    profiles = defaultdict(lambda: defaultdict(Counter))
    changes, comparisons, detail = (defaultdict(Counter) for _ in range(3))
    reversals = Counter({str(n): 0 for n in range(17)})
    timing = {k: Counter(never=0) for k in ("first", "through_16")}
    examples = {}
    with ExitStack() as stack:
        tables = {name: csv.reader(stack.enter_context(path.open(newline="")), strict=True)
                  for name, path in files.items()}
        for name, rows in tables.items():
            match(rows, *HEADERS[name].split(","))
        for world in range(first, first + count):
            environment = orders(world, tables["tickets"], changes)
            paths = {}
            for branch in BRANCHES:
                start = Fraction(1, 4) if len(branch) == 1 else paths[branch[0]][-1]
                for name in (branch, "F" + branch):
                    paths[name] = practice(world, name, start, environment, tables, training[name])
            tasks, results = evaluate(world, paths, tables, profiles)
            compare(world, tasks, results, comparisons, detail, examples)
            reversal(results, reversals, timing)
        for name, rows in tables.items():
            check(next(rows, None) is None, (name, "extra row"))
        row_counts = {name: rows.line_num - 1 for name, rows in tables.items()}

    net = {k: v["net_scans"] > 0 for k, v in comparisons.items()}
    separation = comparisons["V-S"]["positive"] * 2 > count and net["V-S"]
    reverse = reversals["16"] * 2 > count and all(net[k] for k in COMPARISONS[1:4])
    for field, expected in (("profiles", profiles), ("practice", training), ("bias_changes", changes),
                            ("comparisons", comparisons), ("reversals", reversals),
                            ("separation_supported", separation), ("reversal_supported", reverse)):
        same(summary[field], expected, field)
    independent = {k: net[k] and comparisons[k]["positive"] > comparisons[k]["negative"]
                   for k in COMPARISONS[:4]}
    return dict(first=first, worlds=count, rows=row_counts, belief_equivalent_pairs=65 * 16,
                source_hashes=hashes, separation_supported=separation, reversal_supported=reverse,
                independent_checks=independent, comparisons=comparisons, detail=detail,
                terminal={k: v["16"] for k, v in profiles.items()}, practice=training,
                bias_changes=changes, reversals=reversals, reversal_timing=timing,
                examples=examples)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="One trial directory containing the six CSV files")
    print(json.dumps(replay(parser.parse_args().folder), indent=2, sort_keys=True))
