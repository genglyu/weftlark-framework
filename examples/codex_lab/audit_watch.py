"""Blind spots and the price of interrupting a successful trajectory."""

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from examples.authoring import audit, policy, study
from weftlark.lock import Archive, canonical, digest, require

from . import loads, physics, watch

LEVELS = ("original", "position", "motion", "projection")


def cause(truth, goal):
    """Only the offline referee sees the final position and instantaneous speeds."""
    errors = [
        max(abs(p - g) for p, g in zip(q, goal, strict=True))
        for q, _ in truth[-policy.WINDOW :]
    ]
    if max(errors[:-1]) > policy.TOLERANCE:
        return "rounded"
    if errors[-1] > policy.TOLERANCE:
        return "last_position"
    return "speed_only"


def outcome(grade):
    checks = [grade[k] for k in ("target", "constraints", "history")]
    if "fail" in checks:
        return "failure"
    return "unknown" if "unknown" in checks else "success"


def describe(group):
    counts = Counter()
    reasons = Counter()
    times = Counter()
    residual = Counter()
    levels = [Counter(missed=0, interrupted_success=0) for _ in LEVELS]
    for store, row, guarded in group:
        readings, _, truth = watch.reference(store, row)
        goal = row["scene"]["goal"]
        success = row["result"] == "success"
        missed = not success and not row["asks"]
        counts["original_success"] += success
        counts["original_missed"] += missed
        counts["original_asks"] += bool(row["asks"])
        for j, level in enumerate(levels):
            _, reason = watch.expected(readings, goal, j)
            level["missed"] += missed and reason is None
            level["interrupted_success"] += success and reason is not None

        reason = guarded["request"]
        grade = outcome(guarded["grade"])
        counts[grade] += 1
        counts["writes"] += len(guarded["writes"])
        if reason:
            reasons[reason] += 1
            times[str(len(guarded["writes"]) * 50)] += 1
        if missed:
            if reason:
                counts["caught"] += 1
                counts["caught_before_violation"] += grade == "unknown"
            else:
                residual[cause(truth, goal)] += 1

    n = len(group)
    false_alarms = levels[-1]["interrupted_success"]
    require(
        counts["original_success"] + counts["original_missed"] + counts["original_asks"] == n
        and counts["success"] + counts["unknown"] + counts["failure"] == n
        and counts["caught"] + residual.total() == counts["original_missed"]
        and counts["success"] + false_alarms == counts["original_success"]
        and residual.total() == levels[-1]["missed"]
        and counts["success"] + reasons.total() + residual.total() == n,
        "wrong_denominator",
    )
    keys = (
        "success",
        "unknown",
        "failure",
        "original_success",
        "original_missed",
        "original_asks",
        "writes",
        "caught",
        "caught_before_violation",
    )
    return dict(
        conditions=n,
        **{k: counts[k] for k in keys},
        requests=reasons,
        by_ms=times,
        missed=residual,
        replay=dict(zip(LEVELS, levels, strict=True)),
    )


def earlier_gaps(earlier):
    """The prior stress cases informed design. Never add these to the new sample."""
    gaps = Counter()
    levels = [Counter(missed=0, interrupted_success=0) for _ in LEVELS]
    count = 0
    for sdk in loads.FIXTURES:
        folder = earlier / sdk / "budget"
        store = Archive(folder / "objects")
        data = study.load(folder, "extra.json")
        seen = set()
        for j, state in enumerate(watch.decisions(earlier, sdk)):
            choice = state["choices"]["reserve"]["choice"]
            for i in range(8):
                row = data[f"budget.{sdk}.test.{j}.codex.{choice}.stress.{i}"]
                audit.evidence(store, row, seen)
                readings, _, truth = watch.reference(store, row)
                goal = row["scene"]["goal"]
                missed = not row["asks"] and row["result"] == "failure"
                if missed:
                    gaps[cause(truth, goal)] += 1
                for level, result in enumerate(levels):
                    _, reason = watch.expected(readings, goal, level)
                    result["missed"] += missed and reason is None
                    result["interrupted_success"] += (
                        row["result"] == "success" and reason is not None
                    )
                count += 1
    return dict(conditions=count, cause=gaps, replay=dict(zip(LEVELS, levels, strict=True)))


def summarize(earlier, out):
    pairs = defaultdict(list)
    for sdk in loads.FIXTURES:
        for name, band, store, row, controlled in watch.series(earlier, out, sdk):
            # Compare each paired prefix against the independent physical update.
            n = len(controlled["writes"])
            check = row | dict(commands=n, receipts=n, grade=controlled["grade"])
            commits = [dict(op="commit", values=v) for v in controlled["writes"]]
            physics.integrate(check, dict(log=commits, truth=controlled["truth"]))
            pairs[name, band].append((store, row, controlled))
    results = {}
    for name in watch.POLICIES:
        groups = {str(b): pairs[name, str(b)] for b in watch.OFFSETS}
        rows = [pair for group in groups.values() for pair in group]
        results[name] = dict(
            total=describe(rows), **{b: describe(g) for b, g in groups.items()}
        )
    return dict(
        design={sdk: digest(canonical(watch.design(earlier, sdk))) for sdk in loads.FIXTURES},
        design_inputs=earlier_gaps(earlier),
        pairs=sum(len(g) for g in pairs.values()),
        results=results,
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("earlier", type=Path)
    cli.add_argument("out", type=Path)
    cli.add_argument("--compare", type=Path)
    args = cli.parse_args()
    report = summarize(args.earlier, args.out)
    if args.compare:
        require(
            canonical(report) == canonical(study.load(args.compare.parent, args.compare.name)),
            "changed_watch",
        )
    print(json.dumps(report, sort_keys=True, indent=2))
