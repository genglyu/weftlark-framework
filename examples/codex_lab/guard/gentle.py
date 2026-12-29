"""Check the original response with a separate 2 mm move before retraining."""

import argparse
import json
from collections import Counter
from pathlib import Path

from examples.authoring import plan, policy
from weftlark.lock import canonical, digest, parse, require

from .. import budget, small_move, stopping, watch
from . import design, first, future, probe, sandbox, scores


def check(root, prior, sdk, source=None):
    if source:
        (root / sdk).mkdir()
    old = budget.Extra(prior / sdk, sdk, None)
    extra = budget.Extra(root / sdk, sdk, source)
    tables = design.memories(prior)[sdk]
    setups = stopping.design(sdk)["groups"]
    extra.freeze(
        "check.json",
        dict(
            goal=small_move.GOAL,
            samples=small_move.SAMPLES,
            source=digest(Path(small_move.__file__).read_bytes()),
            tables=digest(canonical(tables)),
        ),
    )
    results = {}
    counts = Counter()
    for j, table in enumerate(tables):
        samples = old.play(f"study.{j}.scan", policy.BASELINE, setups[j]["practice"])
        response = small_move.response(old.store, samples[0])
        for shift in design.SHIFTS:
            c = design.Case(sdk, j, shift, small_move.GOAL)
            scene = plan.scene(c.load, *c.goal)
            (row,) = extra.play(f"confirm.{j}.{shift}", table, [scene])
            counts[row["result"]] += 1
            if not plan.acceptable(row):
                results[c.block] = None
                continue
            q, u, _ = watch.reference(extra.store, row)
            n = small_move.SAMPLES
            same = small_move.consistent(response, q[1 : n + 1], u[:n])
            results[c.block] = same
            counts["compatible"] += same
            counts["incompatible_at_center"] += not same and not shift
            counts["compatible_after_shift"] += same and bool(shift)
    require(set(extra.raw) == extra.seen, "extra_probe")
    if source:
        extra.freeze("extra.json", extra.raw)
    extra.freeze("results.json", list(results.items()))
    return results, counts


def assess(rows, records, checks, slot, mode, returned=False):
    selected = []
    checks_made = 0
    for c, row in rows:
        ask = probe.request(row["exits"][slot], mode)
        checks_made += ask
        key = (c.sdk, c.group, 0) if returned else c.block
        if ask and checks[key] is None:
            continue
        reopen = ask and not checks[key]
        selected.append((c, dict(exits={"check": dict(practice=reopen)})))
    after = scores.next_tasks(selected, records, "check", returned=returned)
    n = len(rows)
    missing = (n - len(selected)) * len(design.LATER)
    fields = ("triggered", "missed_blocks", "unneeded", "success", "failure", "unknown")
    return dict(
        n=n,
        probes=checks_made,
        total_cost=checks_made + after["cost"],
        tasks=n * len(design.LATER),
        not_run=missing + after["abstained"],
        **{k: after[k] for k in fields},
    )


def summarize(root, prior, primary):
    counts, checks = Counter(), {}
    records, rows = {}, []
    for sdk in design.SDKS:
        answers, stats = check(root, prior, sdk)
        checks.update(answers)
        counts.update(stats)
    require(len(checks) == 220, "missing_check")
    for sdk in design.SDKS:
        records.update(future.run(primary, sdk)[0])
        rows.extend(first.read(primary, sdk))
    require(checks.keys() == records.keys(), "missing_block")
    report = dict(diagnostics=counts, signature=digest(canonical(list(checks.items()))))
    for group in ("load", "pulse", "returned"):
        returned = group == "returned"
        subset = [
            (c, r)
            for c, r in rows
            if (c.family == "load" and c.shift if returned else c.family == group)
        ]
        report[group] = dict(
            always=assess(subset, records, checks, "separate", "always", returned)
        )
        for mode in ("on_practice", "on_either"):
            report[group][mode] = {
                name: assess(subset, records, checks, name, mode, returned)
                for name in ("separate", *sandbox.CONTENDERS)
            }
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("prior", type=Path)
    cli.add_argument("primary", type=Path)
    cli.add_argument("--source", type=Path, help="run a single SDK in its own process")
    cli.add_argument("--sdk", choices=design.SDKS)
    cli.add_argument("--compare", type=Path)
    args = cli.parse_args()
    if args.source:
        require(args.sdk is not None and not args.compare, "missing_sdk_or_extra_compare")
        check(args.root, args.prior, args.sdk, args.source)
        raise SystemExit(0)
    require(args.sdk is None, "unrequested_sdk")
    report = summarize(args.root, args.prior, args.primary)
    if args.compare:
        require(
            canonical(report) == canonical(parse(args.compare.read_bytes())), "changed_check"
        )
    print(json.dumps(report, sort_keys=True, indent=2))
