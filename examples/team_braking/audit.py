"""Independent audit of the synthetic braking archive. No policy or training imports."""
import argparse
import csv
import gzip
import itertools
import json
import math
import random
import statistics
from collections import defaultdict
from pathlib import Path

GAINS = (.90, .97, 1.04, 1.10)
ARMS = ("independent", "shared", "staggered", "coordinated")
WORLDS = ("matched", "shifted")
PRIOR = math.sqrt(.30 * .62)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def close(a, b, label):
    require(math.isfinite(a) and math.isfinite(b) and math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-12),
            f"{label}: {a!r} != {b!r}")


def choose(hat, gain, target):
    # Absolute error is monotone on each side of the real root.
    scale = hat * (gain / 100.0) ** 2
    lower = min(250, max(25, int(math.sqrt(target / scale))))
    upper = min(250, lower + 1)
    return min((lower, upper), key=lambda u: (abs(scale * (u * u) - target), u))


def inputs(seed):
    def rng(name):
        return random.Random(f"team-braking-v1:{seed}:{name}")
    base_rng = rng("base")
    base = [math.exp(base_rng.uniform(math.log(.30), math.log(.62))) for _ in range(8)]
    shift_rng = rng("shift")
    shifts = []
    for _ in range(8):
        values = [-.09, -.045, .045, .09]
        shift_rng.shuffle(values)
        shifts.append(values)
    ks = {"matched": [[base[s] for s in range(8)] for c in range(4)],
          "shifted": [[base[s] * math.exp(shifts[s][c]) for s in range(8)] for c in range(4)]}
    tr, ph, me = rng("training-target"), rng("training-physics"), rng("training-measurement")
    practice = [[(tr.uniform(.4, 1), ph.gauss(0, .018), me.gauss(0, .065))
                 for r in range(96)] for c in range(4)]
    ir = rng("independent-schedule")
    independent = [[] for c in range(4)]
    for c in range(4):
        for block in range(12):
            order = list(range(8))
            ir.shuffle(order)
            independent[c].extend(order)
    sr = rng("staggered-schedule")
    staggered = [[] for c in range(4)]
    for block in range(12):
        order = list(range(8))
        sr.shuffle(order)
        for c in range(4):
            staggered[c].extend(order[(j + c) % 8] for j in range(8))
    tr, ph = rng("holdout-target"), rng("holdout-physics")
    held = [[[(tr.uniform(.4, 1), ph.gauss(0, .018)) for j in range(8)]
             for s in range(8)] for c in range(4)]
    return ks, practice, independent, staggered, held


def rows(path):
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", newline="", encoding="utf-8") as f:
        yield from csv.DictReader(f)


def snapshots(path):
    with gzip.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            yield json.loads(line)


def grouped(iterator, keys):
    return itertools.groupby(iterator, lambda row: tuple(str(row[k]) for k in keys))


def take_group(groups, expected):
    key, group = next(groups)
    require(key == tuple(map(str, expected)), f"group {key} expected {expected}")
    return list(group)


def finish(groups, label):
    require(next(groups, None) is None, f"extra {label} groups")


def summarize(values):
    return {"n": len(values), "mean": statistics.fmean(values)} if values else {"n": 0, "mean": None}


def percentile(values, p):
    values = sorted(values)
    x = (len(values) - 1) * p
    i = int(x)
    return values[i] + (values[min(i + 1, len(values) - 1)] - values[i]) * (x - i)


def bootstrap_ratio(a, b):
    rng = random.Random(20270101)
    ratios = []
    for _ in range(4000):
        indices = [rng.randrange(len(a)) for _ in a]
        ratios.append(sum(a[i] for i in indices) / sum(b[i] for i in indices))
    return {"ratio": sum(a) / sum(b), "ci95": [percentile(ratios, .025), percentile(ratios, .975)]}


def run(data):
    manifest = json.loads((data / "manifest.json").read_text())
    for field, value in {"seeds": [41000, 41063], "worlds": list(WORLDS), "arms": list(ARMS),
                         "rounds": 96, "repeats": 5, "cpu_limit_ns": 500000000,
                         "gains": list(GAINS), "prior": PRIOR, "offsets": [-.09, -.045, .045, .09],
                         "holdout_per_car_surface": 8,
                         "tolerance_fraction": .05}.items():
        require(manifest[field] == value, f"manifest {field}")
    held_groups = grouped(rows(data / "holdout.csv.gz"), ("world", "seed"))
    trial_groups = grouped(rows(data / "trials.csv.gz"), ("world", "seed", "arm"))
    snap_groups = grouped(snapshots(data / "snapshots.jsonl.gz"), ("world", "seed", "arm"))
    curve_groups = grouped(rows(data / "curves.csv.gz"), ("world", "seed", "arm"))
    timing = {}
    for row in rows(data / "training_time.csv"):
        key = (row["world"], int(row["seed"]), row["arm"], int(row["repeat"]))
        seq = timing.setdefault(key, [])
        r = int(row["round"])
        elapsed, cumulative = int(row["cpu_ns"]), int(row["cumulative_ns"])
        require(r == len(seq) and elapsed >= 0, f"timing order {key} {r}")
        require(cumulative == (seq[-1] if seq else 0) + elapsed, f"timing sum {key} {r}")
        require(cumulative <= 500000000, f"CPU limit {key} {r}")
        seq.append(cumulative)
    require(len(timing) == 64 * 2 * 4 * 5 and all(len(v) == 97 for v in timing.values()), "timing dimensions")
    result = {world: defaultdict(list) for world in WORLDS}
    deployment = {(w, a): [0, 0] for w in WORLDS for a in ARMS}
    checks = defaultdict(int)
    deployment_checksum = 0
    for seed in range(41000, 41064):
        ks, practice, independent, staggered, held = inputs(seed)
        for world in WORLDS:
            truth = ks[world]
            hr = take_group(held_groups, (world, seed))
            require(len(hr) == 256, f"holdout size {world} {seed}")
            for i, row in enumerate(hr):
                c, s, j = i // 64, (i // 8) % 8, i % 8
                require((int(row["car"]), int(row["surface"]), int(row["case"])) == (c, s, j), "holdout identity")
                target, eps = held[c][s][j]
                for field, value in (("target", target), ("epsilon", eps), ("k", truth[c][s]), ("g", GAINS[c])):
                    close(float(row[field]), value, f"holdout {field}")
            cache = {}
            def car_score(c, s, hat):
                key = c, s, hat
                if key not in cache:
                    total = 0
                    for target, eps in held[c][s]:
                        u = choose(hat, GAINS[c], target)
                        d = truth[c][s] * (GAINS[c] * u / 100) ** 2 * math.exp(eps)
                        total += abs(d - target) <= .05 * target
                    cache[key] = total
                return cache[key]
            for arm in ARMS:
                key = (world, seed, arm)
                tr = take_group(trial_groups, key)
                sn = take_group(snap_groups, key)
                cr = take_group(curve_groups, key)
                require((len(tr), len(sn), len(cr)) == (384, 97, 97), f"dimensions {key}")
                sums = [[0.] * 8 for c in range(4)]
                counts = [[0] * 8 for c in range(4)]
                schedule = staggered if arm in ("staggered", "coordinated") else independent
                curve, weak, times = [], [], []
                for r in range(97):
                    hats = [[math.exp(sums[c][s] / counts[c][s]) if counts[c][s] else PRIOR
                             for s in range(8)] for c in range(4)]
                    require(sn[r]["round"] == r and cr[r]["round"] == str(r), f"round {key} {r}")
                    require(len(sn[r]["estimates"]) == 4, "snapshot cars")
                    for c in range(4):
                        require(len(sn[r]["estimates"][c]) == 8, "snapshot surfaces")
                        for s in range(8):
                            close(sn[r]["estimates"][c][s], hats[c][s], f"snapshot {key} {r} {c} {s}")
                    scores = [sum(car_score(c, s, hats[c][s]) for s in range(8)) for c in range(4)]
                    require(int(cr[r]["passed"]) == sum(scores) and int(cr[r]["total"]) == 256, f"score {key} {r}")
                    tm = statistics.median(timing[world, seed, arm, rep][r] for rep in range(5))
                    require(int(cr[r]["cumulative_ns"]) == tm, f"median time {key} {r}")
                    curve.append(sum(scores))
                    weak.append(min(scores))
                    times.append(tm)
                    checks["snapshots"] += 1
                    checks["curves"] += 1
                    if r == 96:
                        for c in range(4):
                            for s in range(8):
                                for target, eps in held[c][s]:
                                    u = choose(hats[c][s], GAINS[c], target)
                                    # Independently enumerate final actions to verify the optimizer.
                                    optimum = min(range(25, 251), key=lambda v: abs(
                                        hats[c][s] * (GAINS[c] / 100.0) ** 2 * (v * v) - target))
                                    require(u == optimum, "final action disagreement")
                                    if world == "matched" and arm == "shared":
                                        deployment_checksum += u
                                    d = truth[c][s] * (GAINS[c] * u / 100) ** 2 * math.exp(eps)
                                    deployment[world, arm][0] += 1
                                    deployment[world, arm][1] += abs(d - target) <= .05 * target
                        continue
                    increments = []
                    for c in range(4):
                        row = tr[r * 4 + c]
                        s = schedule[c][r]
                        require((int(row["round"]), int(row["car"]), int(row["surface"])) == (r + 1, c, s),
                                f"trial identity {key} {r} {c}")
                        target, eps, noise = practice[c][r]
                        u = choose(hats[c][s], GAINS[c], target)
                        require(int(row["u"]) == u, f"trial action {key} {r} {c}")
                        scale = (GAINS[c] * u / 100) ** 2
                        distance = truth[c][s] * scale * math.exp(eps)
                        observed = distance * math.exp(noise)
                        logcoef = math.log(observed / scale)
                        for field, value in (("target", target), ("epsilon", eps), ("measure_epsilon", noise),
                                             ("g", GAINS[c]), ("k", truth[c][s]), ("true_distance", distance),
                                             ("observed", observed), ("log_coefficient", logcoef)):
                            close(float(row[field]), value, f"trial {key} {r} {c} {field}")
                        increments.append((c, s, logcoef))
                        checks["trials"] += 1
                    # No observation is available until every action has been chosen.
                    for origin, s, value in increments:
                        recipients = range(4) if arm in ("shared", "coordinated") else (origin,)
                        for c in recipients:
                            sums[c][s] += value
                            counts[c][s] += 1
                achieved = next((r for r in range(3, 97) if min(curve[r-2:r+1]) >= 218), None)
                result[world][arm].append({"round": achieved, "curve": curve, "weak": weak, "times": times})
    for group, label in ((held_groups, "holdout"), (trial_groups, "trials"),
                         (snap_groups, "snapshots"), (curve_groups, "curves")):
        finish(group, label)
    timing_report = json.loads((data / "timing.json").read_text())
    require(timing_report["requests"] == 16384 and timing_report["distinct_compilations"] == 2048,
            "deployment timing dimensions")
    verification = {(v["world"], v["arm"]): v for v in timing_report["verification"]}
    require(len(verification) == len(timing_report["verification"]) == 8, "deployment verification dimensions")
    for key, (n, passed) in deployment.items():
        v = verification[key]
        require(v["n"] == n and v["search_pass"] == v["direct_pass"] == v["compiled_pass"] == passed
                and v["action_disagreements"] == 0, f"deployment verification {key}")
    repeats = timing_report["repeats"]
    require(isinstance(repeats, int) and repeats > 0, "deployment timing repeats")
    timing_rows = list(rows(data / "timing.csv"))
    require(len(timing_rows) == 8 * repeats, "deployment timing rows")
    seen = set()
    for row in timing_rows:
        key = int(row["repeat"]), row["method"]
        require(key not in seen and 0 <= key[0] < repeats
                and key[1] in ("search", "direct", "compiled", "timer", "search_batch", "direct_batch",
                               "compiled_batch", "empty_batch") and int(row["n"]) == 16384,
                f"deployment timing identity {key}")
        seen.add(key)
        if key[1].endswith("_batch"):
            require(int(row["checksum"]) == (0 if key[1] == "empty_batch" else deployment_checksum)
                    and int(row["cpu_ns"]) > 0 and int(row["wall_ns"]) > 0, f"batch {key}")
    report = {"checks": dict(checks), "deployment": {}, "worlds": {},
              "deployment_timing": {"requests": 16384, "repeats": repeats,
                                    "matched_shared_action_checksum": deployment_checksum,
                                    "reported_hot_raw": timing_report["hot_raw"],
                                    "note": "Timing observations checked for dimensions and batch checksums, not remeasured."}}
    for world in WORLDS:
        arms = result[world]
        out = {}
        for arm in ARMS:
            entries = arms[arm]
            rounds = [e["round"] for e in entries]
            out[arm] = {"achieved": sum(r is not None for r in rounds), "seeds": 64,
                        "censored_mean_practice": statistics.fmean(4 * (r or 96) for r in rounds),
                        "full_training_cpu_ns": summarize([e["times"][96] for e in entries]),
                        "checkpoints": {str(r): {"mean_passed_of_256": statistics.fmean(e["curve"][r] for e in entries),
                                                "mean_weakest_car_passed_of_64": statistics.fmean(e["weak"][r] for e in entries)}
                                        for r in (24, 48, 96)}}
        comparisons = {}
        for a, b in (("independent", "shared"), ("staggered", "coordinated")):
            aa, bb = arms[a], arms[b]
            paired = [(x["times"][x["round"]], y["times"][y["round"]])
                      for x, y in zip(aa, bb) if x["round"] is not None and y["round"] is not None]
            comparisons[a + "_over_" + b] = {
                "practice": bootstrap_ratio([4 * (x["round"] or 96) for x in aa],
                                            [4 * (y["round"] or 96) for y in bb]),
                "both_achieved": len(paired),
                "cpu_ratio_of_means": sum(x for x, y in paired) / sum(y for x, y in paired) if paired else None}
        equal = {arm: [] for arm in ARMS}
        for i in range(64):
            limit = min(arms[a][i]["times"][96] for a in ARMS)
            for arm in ARMS:
                e = arms[arm][i]
                r = max(j for j in range(97) if e["times"][j] <= limit)
                equal[arm].append((r, e["curve"][r]))
        report["worlds"][world] = {"arms": out, "comparisons": comparisons,
            "equal_cpu_and_practice": {a: {"mean_round": statistics.fmean(x[0] for x in v),
                                           "mean_passed_of_256": statistics.fmean(x[1] for x in v)}
                                       for a, v in equal.items()}}
        for arm in ARMS:
            n, passed = deployment[world, arm]
            report["deployment"][world + "/" + arm] = {"n": n, "passed": passed}
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", required=True, type=Path, help="JSON report file")
    p.add_argument("--data", type=Path, help="Archive directory, defaults to report parent")
    args = p.parse_args()
    report = run(args.data or args.out.parent)
    args.out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Audit passed: {report['checks']}; report {args.out}")


if __name__ == "__main__":
    main()
