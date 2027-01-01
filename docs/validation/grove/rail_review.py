"""Score archived rail trips directly, without replaying physics or using Grove."""

import csv
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from statistics import mean

ARCHIVE = Path(__file__).resolve().parents[1] / "rail"
CSV_SHA = "9d2056f2749215d6b3b4ef851926e0686d618e774a62326dce9d7725b6f1a4cd"
MANIFEST_SHA = "41053d2705908717ac9c5661f1379a39104fb96bc9aa5991b68181d724ab53d9"
BUDGETS = [(1500, 0), (1500, 4), (1500, 5), (1500, 6), (1900, 6)]
INITIAL = ("seed", "gap", "mass", "drag", "lateral", "encoder_bias", "station_bias", "camera")


def read(name, digest):
    raw = (ARCHIVE / name).read_bytes()
    assert hashlib.sha256(raw).hexdigest() == digest, name
    return raw.decode()


def sample(rows, engine, seeds, initial):
    paired = {"quality": [], "retained": []}
    for seed in seeds:
        for method, group in paired.items():
            (row,) = [
                r
                for r in rows
                if r["engine"] == engine
                and r["seed"] == str(seed)
                and r["dt_ns"] == "1000000"
                and r["case"] == "medium." + method
            ]
            state = tuple(row[k] for k in INITIAL)
            reference = initial.setdefault(seed, state)
            assert state == reference, (engine, seed, method)
            group.append(row)
    return paired


def grade(row, ms, requests):
    if row["outcome"] == "failure":
        return "fail"
    fields = ("outcome", "phase", "cause", "target", "history", "constraints")
    finished = ("success", "closed", "finished", "pass", "pass", "pass")
    if tuple(row[k] for k in fields) != finished:
        return "unknown"
    within = int(row["duration_ms"]) <= ms and int(row["requests"]) <= requests
    return "pass" if within else "fail"


def counts(group, ms, requests):
    grades = [grade(r, ms, requests) for r in group]
    return [grades.count(g) for g in ("pass", "fail", "unknown")]


def predict(fit, ms, requests):
    scores = {name: counts(group, ms, requests) for name, group in fit.items()}
    best = "quality" if scores["quality"][0] > scores["retained"][0] else "retained"
    return dict(
        limit_ms=ms, max_requests=requests, choice=best if scores[best][0] else None, **scores
    )


def counterexamples(rows, batch):
    by_id = {r["run"]: r for r in rows}
    fixed, local, shift, missing = [
        by_id[f"{batch}.{n}"] for n in ("0428", "0431", "0437", "0445")
    ]
    assert fixed["end_station_um"] == local["end_station_um"] == "159923"
    assert int(fixed["peak_lag_um"]) > 12000 >= int(local["peak_lag_um"])
    assert fixed["history"] == "fail" and grade(fixed, 1500, 0) == "fail"
    assert grade(local, 1900, 0) == "pass"
    assert shift["cause"] == "help_expired" and grade(shift, 1500, 5) == "unknown"
    assert missing["truth_passed"] == "1" and missing["phase"] == "retiring"
    assert grade(missing, 1500, 0) == "unknown"
    print("At 159923 um, .0428 failed history and .0431 passed.")
    print(".0437 help expired and .0445 retiring both remain unknown.")


def unique(pairs):
    obj = dict(pairs)
    assert len(obj) == len(pairs), "duplicate JSON key"
    return obj


def main(binary):
    manifest = json.loads(read("manifest.json", MANIFEST_SHA))
    rows = list(csv.DictReader(read("trials.csv", CSV_SHA).splitlines()))
    seeds = manifest["seeds"]
    assert seeds == list(range(2026122901, 2026122913)) and manifest["tick_ns"] == 10_000_000
    initial = {}
    fit = sample(rows, "mujoco", seeds[:8], initial)
    predictions = [predict(fit, *budget) for budget in BUDGETS]
    expected = dict(
        batch=manifest["batch"], tick_ms=10, fit_roots=seeds[:8], predictions=predictions
    )
    output = subprocess.check_output([Path(binary).resolve(), ARCHIVE], timeout=15)
    actual = json.loads(output, object_pairs_hook=unique)
    # JSON type equality matters here, e.g. zero counts cannot be false.
    assert json.dumps(actual, sort_keys=True) == json.dumps(expected, sort_keys=True), (
        actual,
        expected,
    )

    held = [sample(rows, engine, seeds[8:], initial) for engine in ("mujoco", "physx")]
    print("Passes for quality,retained[,chosen]. Same four held-out seeds per engine.")
    print("ms/requests   fit /8   choice      MuJoCo /4   PhysX /4")
    for (ms, requests), p in zip(BUDGETS, predictions, strict=True):
        choice = p["choice"]
        fit_pass = f"{p['quality'][0]},{p['retained'][0]}"
        line = f"{ms}/{requests}        {fit_pass:<9}{choice or 'abstain':<8}"
        for pairs in held:
            ok = {k: counts(v, ms, requests)[0] for k, v in pairs.items()}
            line += f"    {ok['quality']},{ok['retained']},{ok.get(choice, '-')}   "
        print(line.rstrip())
    quality = fit["quality"]
    elapsed, calls = (mean(int(r[k]) for r in quality) for k in ("duration_ms", "requests"))
    joint = counts(quality, 1500, 5)[0]
    assert elapsed <= 1500 and calls <= 5 and joint == 3
    print(f"Quality means {elapsed} ms, {calls} requests. Joint 1500/5 passes {joint}/8.")
    counterexamples(rows, manifest["batch"])


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python3 -IB rail_review.py PATH_TO_RAIL_BUDGET")
    main(sys.argv[1])
