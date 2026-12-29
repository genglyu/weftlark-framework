"""Prospective simulation-only follow-up to the exploratory 1..12 budget sweep.

Measure when a local owner could stop trying tables. Each policy sees a prefix
only. All controls are evaluated before any holdout cases become available.
"""

import argparse
import json
from pathlib import Path

from examples.authoring import audit, bench, plan, policy, study
from weftlark.lock import canonical, digest, parse, require

from . import budget, loads, package, retune

LOADS = tuple(range(900, 2701, 200))
GOALS = ((14600, 5900), (-9700, 12900), (7300, -14100), (-13300, -12400))
BANDS = {"inside": 4, "outside": 14, "stress": 24}
# Stop at the first qualified table, require 4x margin, or spend a fixed cap.
# If a margin is not reached by the cap, take the best qualified table available.
POLICIES = {
    "first_pass": ("codex", 12, 1.0),
    "reserve": ("codex", 12, 0.25),
    "seven": ("codex", 7, None),
    "full": ("codex", 12, None),
    "reference": ("reference", 12, None),
    "reference_reserve": ("reference", 12, 0.25),
}


def design(sdk):
    groups = []
    for load in LOADS:
        groups.append(
            dict(
                practice=[plan.scene(load * x // 100, -11200, 12100) for x in (100, 95, 105)],
                tests={
                    b: [
                        plan.scene(load * (100 + shift) // 100, *goal)
                        for shift in (-p, p)
                        for goal in GOALS
                    ]
                    for b, p in BANDS.items()
                },
            )
        )
    trials = [
        canonical(s) for group in groups for band in group["tests"].values() for s in band
    ]
    earlier = {
        canonical(s)
        for m in loads.LOADS
        for band in loads.conditions(m)["withheld"].values()
        for s in band
    }
    training = {canonical(s) for g in groups for s in g["practice"]}
    require(
        len(set(trials)) == len(trials) and not (training | earlier).intersection(trials),
        "shared_case",
    )
    prior = study.load(package.FIXTURE.parent / "authoring", "results.json")
    (reference,) = {f["tool"] for f in prior["fixtures"]}
    return dict(
        sdk=sdk,
        groups=groups,
        policies=POLICIES,
        tools=dict(reference=reference, codex=package.REVIEWED),
        rules={
            Path(f).name: digest(Path(f).read_bytes())
            for f in (
                __file__,
                budget.__file__,
                retune.__file__,
                loads.__file__,
                plan.__file__,
                policy.__file__,
                bench.__file__,
                bench.judge.__file__,
            )
        },
    )


def stop(scores, cap, threshold):
    """No holdout data, scene label, future scores or direct simulator access."""
    best = None
    count = 0
    for _ in range(cap):
        try:
            score = next(scores)
        except StopIteration:
            break
        count += 1
        if score is not None:
            if best is None or score < best:
                best = score
            if threshold is not None and score[0] <= threshold:
                break
    return dict(tried=count, choice=best[-1] if best is not None else None)


def train(ledger, j, cases, tools):
    scans = ledger.play(f"study.{j}.scan", policy.BASELINE, cases)
    inputs = [bench.observations(ledger.store, r) for r in scans]
    raw = dict(
        reference=loads.reference(inputs, tools["reference"]),
        codex=package.generate(package.reviewed()["source"].encode(), inputs, tools["codex"]),
    )
    tables = {name: policy.candidates(data, budget=plan.BUDGET) for name, data in raw.items()}
    choices = {}
    for author, candidates in tables.items():
        # The full-budget control supplies each outcome at most once.
        observations = [
            ledger.play(f"study.{j}.{author}.{i}", t, cases) for i, t in enumerate(candidates)
        ]
        for name, (tool, cap, threshold) in POLICIES.items():
            if author == tool:
                prefix = (
                    retune.score(rows, i, candidates[i]) for i, rows in enumerate(observations)
                )
                choices[name] = stop(prefix, cap, threshold)
    return dict(tables=tables, choices=choices)


def study_one(out, sdk, source=None):
    target = out / sdk
    if source is not None:
        target.mkdir(exist_ok=False)
    ledger = budget.Extra(target, sdk, source)
    spec = design(sdk)
    ledger.freeze("stopping.json", spec)
    states = [
        train(ledger, j, group["practice"], spec["tools"])
        for j, group in enumerate(spec["groups"])
    ]
    ledger.freeze("decisions.json", states)
    calibration = len(ledger.seen)
    outcomes = {name: dict(practice=0, **{b: [] for b in BANDS}) for name in POLICIES}
    for j, (state, group) in enumerate(zip(states, spec["groups"], strict=True)):
        cache = {}
        for name, (tool, _, _) in POLICIES.items():
            decision = state["choices"][name]
            outcomes[name]["practice"] += decision["tried"] * len(group["practice"])
            choice = decision["choice"]
            for band, cases in group["tests"].items():
                if choice is None:
                    rows = [None] * len(cases)
                else:
                    table = state["tables"][tool][choice]
                    key = (band, digest(canonical(table)))
                    if key not in cache:
                        cache[key] = ledger.play(
                            f"test.{j}.{tool}.{choice}.{band}", table, cases
                        )
                    rows = cache[key]
                outcomes[name][band].extend(rows)
    require(set(ledger.raw) == ledger.seen, "unexpected_trial")
    if source is not None:
        ledger.freeze("extra.json", ledger.raw)
    return outcomes, len(ledger.seen), calibration, states


def summarize(out):
    runs = [study_one(out, sdk) for sdk in loads.FIXTURES]
    result = {}
    for name in POLICIES:
        entry = dict(practice=sum(r[name]["practice"] for r, *_ in runs))
        for band in BANDS:
            data = [r for stats, *_ in runs for r in stats[name][band]]
            attempted = [r for r in data if r is not None]
            checks = audit.describe(attempted)
            entry[band] = dict(
                total=len(data),
                success=sum(map(plan.acceptable, attempted)),
                abstained=len(data) - len(attempted),
                unknown=sum(r["result"] == "unknown" for r in attempted),
                asks=sum(bool(r["asks"]) for r in attempted),
                missed=checks["failure_without_request"],
                missed_speed_only=checks["speed_only_without_request"],
            )
        result[name] = entry
    return dict(
        designs={sdk: digest(canonical(design(sdk))) for sdk in loads.FIXTURES},
        episodes=sum(s[1] for s in runs),
        calibration=sum(s[2] for s in runs),
        scans=3 * len(runs) * len(LOADS),
        results=result,
        tried={
            name: [s["choices"][name]["tried"] for *_, states in runs for s in states]
            for name in POLICIES
        },
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("out", type=Path)
    cli.add_argument("--run", choices=loads.FIXTURES)
    cli.add_argument("--source", type=Path)
    cli.add_argument("--compare", type=Path)
    args = cli.parse_args()
    if args.run:
        require(args.source is not None, "missing_source")
        _, n, cal, _ = study_one(args.out, args.run, args.source)
        print(args.run, n, "episodes including", cal, "calibration trials")
    else:
        report = summarize(args.out)
        if args.compare:
            require(
                canonical(report) == canonical(parse(args.compare.read_bytes())),
                "changed_result",
            )
        print(json.dumps(report, sort_keys=True, indent=2))
