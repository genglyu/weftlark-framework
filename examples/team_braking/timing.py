"""Measure frozen braking policies using only the standard library.

Run from the repository root with python3 -m examples.team_braking.timing
--data DIR --out DIR. Input truth is used exclusively for scoring.
"""

import argparse
import csv
import gc
import gzip
import json
import math
import os
import platform
import statistics
import sys
import time
from collections import Counter
from pathlib import Path

from . import policy


def distribution(values):
    """Nearest-rank P95 and ordinary median, in nanoseconds."""
    ordered = sorted(values)
    return {
        "n": len(ordered),
        "median_ns": statistics.median(ordered),
        "p95_ns": ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)],
        "mean_ns": statistics.fmean(ordered),
    }


def read_inputs(directory):
    estimates = {}
    with gzip.open(directory / "snapshots.jsonl.gz", "rt", encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            if int(row["round"]) == 96:
                estimates[(row["world"], str(row["seed"]), row["arm"])] = row["estimates"]
    if not estimates:
        raise ValueError("No frozen round 96 snapshots")
    return estimates


def get_hat(estimates, car, surface):
    # JSON objects have string keys, arrays have integer indices.
    item = estimates[int(car)] if isinstance(estimates, list) else estimates[str(car)]
    return float(item[int(surface)] if isinstance(item, list) else item[str(surface)])


def verify(directory, estimates):
    """Decision calls receive only k_hat, gain and target. Truth is scored later."""
    policies = {}
    counts = {}
    samples = []
    mismatches = []
    with gzip.open(directory / "holdout.csv.gz", "rt", encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            world, seed = row["world"], row["seed"]
            car, surface = row["car"], row["surface"]
            gain, target = float(row["g"]), float(row["target"])
            for arm in ("independent", "staggered", "shared", "coordinated"):
                hat = get_hat(estimates[(world, seed, arm)], car, surface)
                key = (hat, gain)
                if key not in policies:
                    policies[key] = policy.compile_policy(hat, gain)
                search_u = policy.search(hat, gain, target)
                compiled_u = policies[key](target)
                direct_u = policy.command(hat, gain, target)
                if search_u != compiled_u or search_u != direct_u:
                    if len(mismatches) < 20:
                        mismatches.append([world, seed, arm, car, surface, row["case"], search_u, compiled_u, direct_u])
                # Physical truth and disturbance are deliberately read after both decisions.
                k, epsilon = float(row["k"]), float(row["epsilon"])
                def passed(u):
                    distance = k * (gain * u / 100.0) ** 2 * math.exp(epsilon)
                    return abs(distance - target) <= 0.05 * target
                group = counts.setdefault((world, arm), Counter())
                group["n"] += 1
                group["search_pass"] += passed(search_u)
                group["compiled_pass"] += passed(compiled_u)
                group["direct_pass"] += passed(direct_u)
                group["action_disagreements"] += search_u != compiled_u or search_u != direct_u
                if world == "matched" and arm == "shared":
                    samples.append((hat, gain, target))
    summary = [
        {"world": world, "arm": arm, **dict(count)}
        for (world, arm), count in sorted(counts.items())
    ]
    return samples, summary, mismatches


def measure(samples, repeats):
    """Warm both paths, alternate AB/BA order, and measure full batches separately."""
    keys = list(dict.fromkeys((hat, gain) for hat, gain, _ in samples))
    compilation = []
    compiled = {}
    for key in keys:
        start = time.perf_counter_ns()
        compiled[key] = policy.compile_policy(*key)
        compilation.append(time.perf_counter_ns() - start)
    requests = [(hat, gain, target, compiled[(hat, gain)]) for hat, gain, target in samples]
    if not requests:
        raise ValueError("No matched/shared requests")
    for hat, gain, target, fn in requests:
        if not policy.search(hat, gain, target) == fn(target) == policy.command(hat, gain, target):
            raise ValueError("Warmup action mismatch")
    def empty(hat, gain, target):
        return 0
    def run_batch(which):
        checksum = 0
        for hat, gain, target, fn in requests:
            if which == "search":
                checksum += policy.search(hat, gain, target)
            elif which == "compiled":
                checksum += fn(target)
            elif which == "direct":
                checksum += policy.command(hat, gain, target)
            else:
                checksum += empty(hat, gain, target)
        return checksum
    rows = []
    all_times = {name: [] for name in ("search", "direct", "compiled", "timer")}
    original_gc = gc.isenabled()
    gc.disable()
    try:
        for repeat in range(repeats):
            times = {name: [] for name in all_times}
            for index, (hat, gain, target, fn) in enumerate(requests):
                order = ("search", "direct", "compiled") if (index + repeat) % 2 == 0 else ("compiled", "direct", "search")
                for name in order:
                    start = time.perf_counter_ns()
                    if name == "search":
                        policy.search(hat, gain, target)
                    elif name == "direct":
                        policy.command(hat, gain, target)
                    else:
                        fn(target)
                    times[name].append(time.perf_counter_ns() - start)
                start = time.perf_counter_ns()
                empty(hat, gain, target)
                times["timer"].append(time.perf_counter_ns() - start)
            for name, values in times.items():
                all_times[name].extend(values)
                rows.append({"repeat": repeat, "method": name, **distribution(values)})
            order = ("search", "direct", "compiled", "empty") if repeat % 2 == 0 else ("empty", "compiled", "direct", "search")
            sums = {}
            for name in order:
                wall = time.perf_counter_ns()
                cpu = time.process_time_ns()
                checksum = run_batch(name)
                cpu = time.process_time_ns() - cpu
                wall = time.perf_counter_ns() - wall
                rows.append({"repeat": repeat, "method": name + "_batch", "n": len(requests),
                             "wall_ns": wall, "cpu_ns": cpu, "checksum": checksum})
                sums[name] = checksum
            if not sums["search"] == sums["compiled"] == sums["direct"]:
                raise ValueError("Batch checksum mismatch")
    finally:
        if original_gc:
            gc.enable()
    return {
        "requests": len(requests),
        "distinct_compilations": len(keys),
        "compilation": distribution(compilation),
        "hot_raw": {name: distribution(values) for name, values in all_times.items()},
        "repeats": repeats,
        "gc_disabled_during_measurement": True,
        "timing_note": "Raw per-call wall times include timer and dispatch overhead; timer is an empty function control. Batch CPU and wall times include loop overhead. Compilation measured once per distinct (k_hat, gain), after verification has warmed the interpreter.",
    }, rows


def self_test():
    # Include out-of-range targets, endpoints and exact candidate distances.
    for hat, gain in ((0.7, 0.8), (2.0, 1.0), (4.3, 1.4)):
        fn = policy.compile_policy(hat, gain)
        targets = [0.00001, 10000.0]
        targets += [hat * (gain * u / 100.0) ** 2 for u in range(25, 251)]
        targets += [hat * (gain * (u + 0.5) / 100.0) ** 2 for u in range(25, 250)]
        scale = policy.coefficient(hat, gain)
        targets += [scale * (u * u + (u + 1) * (u + 1)) / 2 for u in range(25, 250)]
        for target in targets:
            reference = policy.search(hat, gain, target)
            if not 25 <= reference <= 250 or fn(target) != reference or policy.command(hat, gain, target) != reference:
                raise AssertionError((hat, gain, target, reference, fn(target)))


def cpu_model():
    try:
        with open("/proc/cpuinfo", encoding="utf-8") as stream:
            for line in stream:
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or "unknown"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        print("Boundary checks passed")
        if not args.data:
            return
    if args.data is None or args.out is None or args.repeats < 1:
        parser.error("--data and --out are required, and --repeats must be positive")
    affinity = None
    if hasattr(os, "sched_getaffinity") and hasattr(os, "sched_setaffinity"):
        available = os.sched_getaffinity(0)
        os.sched_setaffinity(0, {min(available)})
        affinity = sorted(os.sched_getaffinity(0))
    estimates = read_inputs(args.data)
    samples, counts, mismatches = verify(args.data, estimates)
    if any(row["action_disagreements"] for row in counts):
        raise ValueError(f"Policy disagreement: {mismatches}")
    results, rows = measure(samples, args.repeats)
    results.update({
        "environment": {"python": sys.version, "implementation": platform.python_implementation(),
                        "platform": platform.platform(), "machine": platform.machine(), "cpu_model": cpu_model(),
                        "cpu_count": os.cpu_count(), "cpu_affinity": affinity, "pid": os.getpid(),
                        "perf_counter": vars(time.get_clock_info("perf_counter")),
                        "process_time": vars(time.get_clock_info("process_time"))},
        "verification": counts,
        "mismatch_examples": mismatches,
        "sampling": "All frozen round 96 matched/shared holdout requests, one per holdout row. All worlds and arms checked for action and outcome equivalence.",
    })
    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / "timing.json").open("w", encoding="utf-8") as stream:
        json.dump(results, stream, indent=2, sort_keys=True)
        stream.write("\n")
    fields = ["repeat", "method", "n", "median_ns", "p95_ns", "mean_ns", "wall_ns", "cpu_ns", "checksum"]
    with (args.out / "timing.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    print(json.dumps(results, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
