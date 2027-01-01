"""Offline stability check for the archived matched primary braking comparison."""
import argparse
import csv
import gzip
import json
import math
import random
import statistics
from collections import defaultdict
from pathlib import Path

GAINS = (.90, .97, 1.04, 1.10)
ARMS = ("independent", "shared")


def records(path):
    with gzip.open(path, "rt", newline="") as f:
        yield from csv.DictReader(f)


def choose(hat, gain, target):
    scale = hat * (gain / 100) ** 2
    lo = max(25, min(250, int(math.sqrt(target / scale))))
    return min((lo, min(250, lo + 1)), key=lambda u: (abs(scale * u * u - target), u))


def probability(k, gain, u, target):
    # Integrate the independent N(0,.018) physical disturbance exactly.
    d = k * (gain * u / 100) ** 2
    a = math.log(.95 * target / d) / (.018 * math.sqrt(2))
    b = math.log(1.05 * target / d) / (.018 * math.sqrt(2))
    return (math.erf(b) - math.erf(a)) / 2


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    curves = defaultdict(dict)
    for row in records(args.data / "curves.csv.gz"):
        if row["world"] == "matched" and row["arm"] in ARMS:
            curves[int(row["seed"]), row["arm"]][int(row["round"])] = int(row["passed"])
    snapshots = defaultdict(dict)
    with gzip.open(args.data / "snapshots.jsonl.gz", "rt") as f:
        for line in f:
            row = json.loads(line)
            if row["world"] == "matched" and row["arm"] in ARMS:
                snapshots[row["seed"], row["arm"]][row["round"]] = row["estimates"]
    trials = defaultdict(list)
    truth = {}
    for row in records(args.data / "trials.csv.gz"):
        if row["world"] == "matched" and row["arm"] in ARMS:
            seed, car, surface = (int(row[x]) for x in ("seed", "car", "surface"))
            trials[seed, row["arm"]].append((int(row["round"]), car, surface, float(row["log_coefficient"])))
            key = seed, surface
            k = float(row["k"])
            if key in truth and not math.isclose(k, truth[key], rel_tol=1e-14):
                raise ValueError("Matched truth differs by vehicle")
            truth[key] = k
    if len(curves) != 128 or any(len(c) != 97 for c in curves.values()):
        raise ValueError("Incomplete curves")
    groups = defaultdict(list)
    selected = []
    for seed in range(41000, 41064):
        # Independent goals are paired across arms and checkpoints.
        goals = {}
        for car in range(4):
            for s in range(8):
                rng = random.Random(f"regression-check-v1:{seed}:{car}:{s}")
                goals[car, s] = [rng.uniform(.4, 1.) for _ in range(512)]
        for arm in ARMS:
            key = seed, arm
            curve = curves[key]
            hit = next((r for r in range(3, 97) if min(curve[j] for j in range(r-2, r+1)) >= 218), None)
            if hit is None:
                raise ValueError("Unexpected censored sequence")
            dip = next((r for r in range(hit+1, 97) if curve[r] < 218), None)
            if len(trials[key]) != 384 or len(snapshots[key]) != 97:
                raise ValueError("Incomplete training history")
            def metrics(r):
                hats = snapshots[key][r]
                history = trials[key]
                losses = []
                for rr, car, s, y in history:
                    if rr <= r:
                        losses.append((math.log(hats[car][s]) - y) ** 2)
                fixed_losses = [(math.log(hats[car][s]) - y) ** 2
                                for rr, car, s, y in history if rr <= hit]
                expected = statistics.fmean(
                    (math.log(hats[c][s]) - math.log(truth[seed, s])) ** 2 + .018**2 + .065**2
                    for c in range(4) for s in range(8))
                bias = expected - (.018**2 + .065**2)
                fresh = 0.
                for c in range(4):
                    for s in range(8):
                        k = truth[seed, s]
                        for target in goals[c, s]:
                            u = choose(hats[c][s], GAINS[c], target)
                            fresh += probability(k, GAINS[c], u, target)
                return dict(round=r, archived_pass=curve[r] / 256,
                            fresh_success=fresh / (4 * 8 * 512),
                            training_log_mse=statistics.fmean(losses),
                            hit_history_log_mse=statistics.fmean(fixed_losses),
                            true_log_bias_mse=bias, expected_new_log_mse=expected,
                            historical_observations=len(losses))
            at_hit, last = metrics(hit), metrics(96)
            groups[arm, "all", "hit"].append(at_hit)
            groups[arm, "all", "last"].append(last)
            if dip is not None:
                at_dip = metrics(dip)
                for stage, value in (("hit", at_hit), ("dip", at_dip), ("last", last)):
                    groups[arm, "fell", stage].append(value)
                # Compare both snapshots on the identical history through the dip.
                through_dip = [(c, s, y) for rr, c, s, y in trials[key] if rr <= dip]
                def dip_history_loss(r):
                    hats = snapshots[key][r]
                    return statistics.fmean((math.log(hats[c][s]) - y) ** 2
                                            for c, s, y in through_dip)
                selected.append(dict(seed=seed, arm=arm, hit=at_hit, dip=at_dip, last=last,
                                     dip_history_observations=len(through_dip),
                                     hit_on_dip_history_log_mse=dip_history_loss(hit),
                                     dip_on_dip_history_log_mse=dip_history_loss(dip)))
    summary = {}
    for (arm, group, stage), items in sorted(groups.items()):
        summary.setdefault(arm, {}).setdefault(group, {})[stage] = {
            "sequences": len(items),
            "fresh_below_85": sum(x["fresh_success"] < .85 for x in items),
            **{k: statistics.fmean(x[k] for x in items) for k in items[0] if k != "round"},
            "mean_round": statistics.fmean(x["round"] for x in items)}
    counts = {arm: sum(x["arm"] == arm for x in selected) for arm in ARMS}
    if counts != {"independent": 13, "shared": 9}:
        raise ValueError(f"Unexpected retrospective groups: {counts}")
    paired = {}
    for arm in ARMS:
        items = [x for x in selected if x["arm"] == arm]
        paired[arm] = dict(
            sequences=len(items),
            fresh_dip_worse=sum(x["dip"]["fresh_success"] < x["hit"]["fresh_success"] for x in items),
            fresh_crossed_below_85=sum(x["hit"]["fresh_success"] >= .85 > x["dip"]["fresh_success"] for x in items),
            fresh_last_better=sum(x["last"]["fresh_success"] > x["hit"]["fresh_success"] for x in items),
            mean_hit_on_dip_history_log_mse=statistics.fmean(x["hit_on_dip_history_log_mse"] for x in items),
            mean_dip_on_dip_history_log_mse=statistics.fmean(x["dip_on_dip_history_log_mse"] for x in items),
            dip_history_loss_improved=sum(x["dip_on_dip_history_log_mse"] < x["hit_on_dip_history_log_mse"] for x in items))
    report = dict(source="c947530 archived matched independent/shared; hit is third consecutive >=218/256",
                  fresh="512 independent uniform goals per car/surface/seed, paired across arms and rounds; Gaussian disturbance integrated analytically",
                  random_seed="regression-check-v1:{seed}:{car}:{surface}",
                  denominators="64 sequences per arm, selected 13/64 and 9/64; 16384 fresh goals per sequence",
                  loss="Historical squared log residuals evaluated at current frozen estimates. hit_history_log_mse uses the same observations through the hit for all checkpoints. Expected new loss adds physical and measurement variances to true log bias squared",
                  limits="Retrospective selection on the same archived holdout creates selection bias. Fresh goals share the same eight surfaces and true coefficients. No causal attribution or generalization to new surfaces.",
                  paired_selected=paired,
                  summary=summary, selected=selected)
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    print(f"Saved {args.out}; selected {counts}")


if __name__ == "__main__":
    main()
