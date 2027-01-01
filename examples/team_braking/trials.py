"""Paired, single-core braking practice simulation. Run with python -m examples.team_braking.trials."""
import argparse
import csv
import gzip
import json
import math
import random
import statistics
import time
from pathlib import Path

from .policy import command

GAINS = (.90, .97, 1.04, 1.10)
OFFSETS = (-.09, -.045, .045, .09)
PRIOR = math.sqrt(.30 * .62)
ARMS = ("independent", "shared", "staggered", "coordinated")
WORLDS = ("matched", "shifted")
ROUNDS = 96
REPEATS = 5
CPU_LIMIT_NS = 500_000_000


def stream(seed, name):
    """Separate reproducible random streams, independent of Python hash randomization."""
    return random.Random(f"team-braking-v1:{seed}:{name}")


def make_inputs(seed):
    base_rng = stream(seed, "base")
    base = [math.exp(base_rng.uniform(math.log(.30), math.log(.62))) for _ in range(8)]
    shift_rng = stream(seed, "shift")
    offsets = []
    for _ in range(8):
        values = list(OFFSETS)
        shift_rng.shuffle(values)
        offsets.append(values)
    coefficients = {
        "matched": [[base[s] for s in range(8)] for _ in range(4)],
        "shifted": [[base[s] * math.exp(offsets[s][c]) for s in range(8)] for c in range(4)],
    }
    target_rng = stream(seed, "training-target")
    true_rng = stream(seed, "training-physics")
    measure_rng = stream(seed, "training-measurement")
    practice = [[(target_rng.uniform(.4, 1.0), true_rng.gauss(0, .018),
                  measure_rng.gauss(0, .065)) for _ in range(ROUNDS)] for _ in range(4)]
    independent = [[0] * ROUNDS for _ in range(4)]
    rng = stream(seed, "independent-schedule")
    for c in range(4):
        for block in range(ROUNDS // 8):
            surfaces = list(range(8))
            rng.shuffle(surfaces)
            independent[c][8 * block:8 * block + 8] = surfaces
    staggered = [[0] * ROUNDS for _ in range(4)]
    rng = stream(seed, "staggered-schedule")
    for block in range(ROUNDS // 8):
        surfaces = list(range(8))
        rng.shuffle(surfaces)
        for c in range(4):
            for j in range(8):
                staggered[c][8 * block + j] = surfaces[(j + c) % 8]
    target_rng = stream(seed, "holdout-target")
    true_rng = stream(seed, "holdout-physics")
    holdout = [[[(target_rng.uniform(.4, 1.0), true_rng.gauss(0, .018))
                 for _ in range(8)] for _ in range(8)] for _ in range(4)]
    return coefficients, practice, independent, staggered, holdout


class Estimates:
    def __init__(self):
        self.sums = [[0.0] * 8 for _ in range(4)]
        self.counts = [[0] * 8 for _ in range(4)]
        self.seen = [set() for _ in range(4)]

    def add(self, recipient, origin, round_number, surface, log_coefficient):
        key = (origin, round_number)
        if key not in self.seen[recipient]:
            self.seen[recipient].add(key)
            self.sums[recipient][surface] += log_coefficient
            self.counts[recipient][surface] += 1

    def get(self, car, surface):
        n = self.counts[car][surface]
        return math.exp(self.sums[car][surface] / n) if n else PRIOR

    def freeze(self):
        return [[self.get(c, s) for s in range(8)] for c in range(4)]


def step(state, arm, r, schedule, practice, coefficients):
    """One synchronous round. Only measurements enter the estimator."""
    new = []
    for car, gain in enumerate(GAINS):
        surface = schedule[car][r]
        target, epsilon, measure_epsilon = practice[car][r]
        k = coefficients[car][surface]
        k_hat = state.get(car, surface)
        u = command(k_hat, gain, target)
        scaled_squared = (gain * u / 100) ** 2
        true_distance = k * scaled_squared * math.exp(epsilon)
        observed = true_distance * math.exp(measure_epsilon)
        log_coefficient = math.log(observed / scaled_squared)
        new.append((car, surface, target, u, observed, true_distance,
                    log_coefficient, k, gain, epsilon, measure_epsilon))
    # Each car decides using the pre-round state. Exchange only new observations.
    for car, surface, *rest in new:
        log_coefficient = rest[4]
        recipients = range(4) if arm in ("shared", "coordinated") else (car,)
        for recipient in recipients:
            state.add(recipient, car, r + 1, surface, log_coefficient)
    return new


def train(arm, practice, coefficients, independent, staggered, capture):
    schedule = staggered if arm in ("staggered", "coordinated") else independent
    start = time.process_time_ns()
    state = Estimates()
    setup_ns = time.process_time_ns() - start
    snapshots = [state.freeze()] if capture else None
    records = [] if capture else None
    times = []
    cumulative = 0
    for r in range(ROUNDS):
        start = time.process_time_ns()
        new = step(state, arm, r, schedule, practice, coefficients)
        elapsed = time.process_time_ns() - start
        if r == 0:
            elapsed += setup_ns
        cumulative += elapsed
        times.append((elapsed, cumulative))
        if capture:
            records.append(new)
            snapshots.append(state.freeze())
    if cumulative > CPU_LIMIT_NS:
        raise RuntimeError(f"{arm} exceeded CPU limit: {cumulative} ns")
    return snapshots, records, times


def score(snapshot, coefficients, holdout):
    """Score the frozen state without feeding holdout results back to training."""
    passed = 0
    for car, gain in enumerate(GAINS):
        for surface in range(8):
            k = coefficients[car][surface]
            estimate = snapshot[car][surface]
            for target, epsilon in holdout[car][surface]:
                u = command(estimate, gain, target)
                distance = k * (gain * u / 100) ** 2 * math.exp(epsilon)
                passed += abs(distance - target) <= .05 * target
    return passed


def run(out):
    out.mkdir(parents=True, exist_ok=True)
    curve_fields = ("world", "seed", "arm", "round", "passed", "total", "cumulative_ns")
    trial_fields = ("world", "seed", "arm", "round", "car", "surface", "target", "u",
                    "observed", "true_distance", "log_coefficient", "k", "g",
                    "epsilon", "measure_epsilon")
    holdout_fields = ("world", "seed", "car", "surface", "case", "target", "k", "g", "epsilon")
    timing_fields = ("world", "seed", "arm", "round", "repeat", "cpu_ns", "cumulative_ns")
    with (gzip.open(out / "curves.csv.gz", "wt", newline="") as curves_file,
          gzip.open(out / "trials.csv.gz", "wt", newline="") as trials_file,
          gzip.open(out / "holdout.csv.gz", "wt", newline="") as holdout_file,
          gzip.open(out / "snapshots.jsonl.gz", "wt") as snapshots_file,
          (out / "training_time.csv").open("w", newline="") as timing_file):
        curves = csv.writer(curves_file)
        trials = csv.writer(trials_file)
        held = csv.writer(holdout_file)
        timing = csv.writer(timing_file)
        for writer, fields in ((curves, curve_fields), (trials, trial_fields),
                               (held, holdout_fields), (timing, timing_fields)):
            writer.writerow(fields)
        for seed in range(41000, 41064):
            worlds, practice, independent, staggered, holdout = make_inputs(seed)
            for world in WORLDS:
                coefficients = worlds[world]
                for car, gain in enumerate(GAINS):
                    for surface in range(8):
                        for case, (target, epsilon) in enumerate(holdout[car][surface]):
                            held.writerow((world, seed, car, surface, case, target,
                                           coefficients[car][surface], gain, epsilon))
                captures = {}
                timing_runs = {arm: [] for arm in ARMS}
                for repeat in range(REPEATS):
                    offset = (seed - 41000 + repeat) % len(ARMS)
                    order = ARMS[offset:] + ARMS[:offset]
                    for arm in order:
                        snapshots, records, times = train(
                            arm, practice, coefficients, independent, staggered, repeat == 0)
                        if repeat == 0:
                            captures[arm] = (snapshots, records)
                        timing_runs[arm].append(times)
                        timing.writerow((world, seed, arm, 0, repeat, 0, 0))
                        for r, (elapsed, cumulative) in enumerate(times, 1):
                            timing.writerow((world, seed, arm, r, repeat, elapsed, cumulative))
                for arm in ARMS:
                    snapshots, records = captures[arm]
                    for r, snapshot in enumerate(snapshots):
                        snapshots_file.write(json.dumps(
                            dict(world=world, seed=seed, arm=arm, round=r,
                                 estimates=snapshot), separators=(",", ":")) + "\n")
                        cumulative = 0 if r == 0 else int(statistics.median(
                            times[r - 1][1] for times in timing_runs[arm]))
                        curves.writerow((world, seed, arm, r,
                                         score(snapshot, coefficients, holdout), 256, cumulative))
                    for r, new in enumerate(records, 1):
                        for (car, surface, target, u, observed, distance, log_coefficient,
                             k, gain, epsilon, measure_epsilon) in new:
                            trials.writerow((world, seed, arm, r, car, surface, target, u,
                                             observed, distance, log_coefficient, k, gain,
                                             epsilon, measure_epsilon))
    manifest = dict(seeds=[41000, 41063], worlds=WORLDS, arms=ARMS, rounds=ROUNDS,
                    repeats=REPEATS, cpu_limit_ns=CPU_LIMIT_NS, gains=GAINS,
                    prior=PRIOR, offsets=OFFSETS, holdout_per_car_surface=8,
                    tolerance_fraction=.05, timing="process_time_ns, median cumulative over five runs",
                    training_timing="state initialization and synchronous step; excludes scoring, snapshots, I/O and input generation",
                    randomness="team-braking-v1 named Python Random streams",
                    evidence="synthetic simulation only")
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    run(parser.parse_args().out)


if __name__ == "__main__":
    main()
