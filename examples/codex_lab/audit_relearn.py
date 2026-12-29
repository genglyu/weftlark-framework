"""Compare the same later tasks under each decision to reopen practice."""

import argparse
import json
from pathlib import Path

from examples.authoring import plan
from weftlark.lock import canonical, digest, parse, require

from . import relearn as lab


def describe(blocks, method):
    tasks = len(lab.FUTURE)
    total = tasks * len(blocks)
    changed = practice = qualify = abstained = 0
    triggered = missed_trigger = extra_trigger = 0
    wins = losses = 0
    rows = []
    for _, active, proposal, old, new in blocks:
        if active[method]:
            triggered += 1
            extra_trigger += not active["referee"]
            practice += proposal["practice"]
            qualify += proposal["checked"]
            if not new:
                abstained += tasks
            else:
                changed += 1
            chosen = new
        else:
            missed_trigger += active["referee"]
            chosen = old
        for i, baseline in enumerate(old):
            a = plan.acceptable(baseline)
            b = bool(chosen) and plan.acceptable(chosen[i])
            wins += not a and b
            losses += a and not b
        rows.extend(chosen)

    success = sum(map(plan.acceptable, rows))
    failed = sum(r["result"] == "failure" for r in rows)
    asked = sum(bool(r["asks"]) for r in rows)
    unknown = sum(r["result"] == "unknown" for r in rows)
    silent = sum(r["result"] == "failure" and not r["asks"] for r in rows)
    require(
        success + failed + unknown + abstained == total
        and success == sum(plan.acceptable(r) for b in blocks for r in b[3]) + wins - losses
        and changed * tasks + abstained == triggered * tasks,
        "unaccounted_outcome",
    )
    scans = len(lab.SCANS) * triggered
    return dict(
        blocks=len(blocks),
        triggered=triggered,
        missed_trigger=missed_trigger,
        on_success=extra_trigger,
        refitted=changed,
        scans=scans,
        practice=practice,
        qualification=qualify,
        trials=scans + practice + qualify,
        tasks=total,
        success=success,
        failure=failed,
        asks=asked,
        missed=silent,
        unknown=unknown,
        abstained=abstained,
        gained=wins,
        lost=losses,
    )


def summarize(earlier, out):
    runs = [lab.study_one(earlier, out, sdk) for sdk in lab.loads.FIXTURES]
    blocks = [b for group, _, _ in runs for b in group]
    by_shift = {}
    for shift in sorted(set(map(abs, lab.SHIFTS))):
        group = [b for b in blocks if abs(b[0]) == shift]
        by_shift[str(shift)] = {m: describe(group, m)["success"] for m in lab.METHODS} | dict(
            total=len(group) * len(lab.FUTURE)
        )
    full = {m: describe(blocks, m) for m in lab.METHODS}
    before = sum(pre for _, pre, _ in runs)
    total = sum(total for _, _, total in runs)
    require(
        before == len(blocks) + full["always"]["trials"]
        and total == before + 2 * full["always"]["tasks"] - full["always"]["abstained"],
        "wrong_count",
    )
    return dict(
        designs={s: digest(canonical(lab.design(earlier, s))) for s in lab.loads.FIXTURES},
        episodes=total,
        before_holdout=before,
        trigger_success=sum(not b[1]["referee"] for b in blocks),
        by_shift=by_shift,
        methods=full,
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
            canonical(report) == canonical(parse(args.compare.read_bytes())),
            "changed_relearning",
        )
    print(json.dumps(report, sort_keys=True, indent=2))
