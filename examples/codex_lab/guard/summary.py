"""Regenerate reports from raw, local, simulation-only evidence."""

import argparse
import json
from collections import Counter
from pathlib import Path

from examples.authoring import study
from weftlark.lock import canonical, digest, parse, require

from . import active, audit, design, first, future, sandbox, scores, windows


def verify_active(root, rows, slot):
    totals = Counter()
    for sdk in design.SDKS:
        totals.update(active.verify(root, sdk, slot=slot))
    result = scores.present(rows, slot)
    require(
        totals["episodes"] == result["n"]
        and totals["requests"] == result["asks"]
        and totals["writes"] == sum(r["exits"][slot]["tick"] for _, r in rows)
        and all(
            totals[k] == result["unassisted_" + k] for k in ("success", "failure", "unknown")
        ),
        "different_active_run",
    )
    return totals


def verify_future(root, rows):
    costs = Counter()
    stats = Counter()
    records = {}
    for sdk in design.SDKS:
        paired, n = future.run(root, sdk)
        require(records.keys().isdisjoint(paired.keys()), "duplicate_rehearsal")
        records.update(paired)
        stats["episodes"] += n
    for block in records.values():
        costs[str(block["cost"])] += 1
        stats["practice"] += block["cost"]
        stats["old"] += len(block["old"])
        stats["new"] += len(block["new"])
    stats["blocks"] = len(records)
    require(
        stats["episodes"] == stats["practice"] + stats["old"] + stats["new"]
        and stats["blocks"] == 220
        and records.keys() == {case.block for case, _ in rows},
        "other_block_counts",
    )
    return dict(**stats, cost_distribution=costs), records


def summarize(root):
    with sandbox.group() as workers:
        rows = audit.first_trials(root, workers)
    live = {s: verify_active(root, rows, s) for s in active.SLOTS}
    counts, records = verify_future(root, rows)
    return dict(
        sources={s: digest(canonical(first.frozen(s))) for s in design.SDKS},
        decisions=first.signature(root),
        first_actions=len(rows),
        distinct_handover_trials=sum(len(row["recoveries"]) for _, row in rows),
        active=live,
        actual_rehearsals=counts,
        **scores.report(rows, records),
    )


def runtime(root):
    # Descriptive local timing only. Never used to select a model or accept an action.
    measurements = {k: [] for k in sandbox.CONTENDERS}
    for sdk in design.SDKS:
        times = study.load(root / sdk, "cpu_ns.json")
        rows = first.read(root, sdk)
        for key in measurements:
            timings = times[key]
            require(
                len(timings) == sum(len(r["answers"][key]) for _, r in rows)
                and all(type(x) is int and x >= 0 for x in timings),
                "bad_timing",
            )
            measurements[key].extend(timings)
    result = {}
    for key, series in measurements.items():
        seq = sorted(series)
        n = len(seq)
        result[key] = dict(
            calls=n,
            p50_ns=seq[(n - 1) // 2],
            p99_ns=seq[(99 * n - 1) // 100],
            max_ns=seq[-1],
            over_5ms=sum(t > 5000000 for t in seq),
        )
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    extra = cli.add_mutually_exclusive_group()
    extra.add_argument("--windows", type=Path)
    extra.add_argument("--cpu", action="store_true")
    cli.add_argument("--compare", type=Path)
    args = cli.parse_args()
    if args.cpu:
        report = runtime(args.root)
    elif args.windows:
        group = [pair for sdk in design.SDKS for pair in first.read(args.root, sdk)]
        report = windows.summarize(args.windows, group)
    else:
        report = summarize(args.root)
    if args.compare:
        require(
            canonical(report) == canonical(parse(args.compare.read_bytes())), "changed_results"
        )
    print(json.dumps(report, indent=2, sort_keys=True))
