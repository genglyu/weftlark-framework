"""What was still recoverable? Counterfactual probes, never policy inputs."""

import argparse
import gzip
from collections import Counter
from pathlib import Path

from examples.authoring import bench
from weftlark.lock import canonical, digest, parse, require

from . import audit, decisions, design, first, motion, sandbox

# All pre-settling handovers after at least one physical measurement. At
# tick 17 or later, holding the previous command and targeting the goal
# writes the same values as the table (provided the host still allows it).
TICKS = range(1, 17)


def test(root, source, sdk):
    bench.setup(source, sdk)
    tables = design.memories()[sdk]
    with gzip.open(root / f"{sdk}.jsonl.gz", "xb", compresslevel=2) as f:
        for i, case in enumerate(first.conditions(sdk)):
            schedule = decisions.commands(tables[case.group], case.goal)
            arms = [motion.simulate(case, schedule, t) for t in TICKS]
            f.write(canonical(arms) + b"\n")
            if (i + 1) % 210 == 0:
                print(sdk, i + 1, "sets of timed handovers", flush=True)


def summarize(folder, rows):
    stats = {k: Counter() for k in ("load", "pulse", "unseen", "jitter", "drift")}
    curves = {k: [0] * len(TICKS) for k in stats}
    windows = []
    for sdk in design.SDKS:
        selected = [(c, r) for c, r in rows if c.sdk == sdk]
        with gzip.open(folder / f"{sdk}.jsonl.gz", "rb") as f:
            for (case, row), line in zip(selected, f, strict=True):
                ref = row["reference"]
                bad = audit.actual_fail(ref["truth"], case.goal)
                tally = stats[case.family]
                tally["n"] += 1
                successful = []
                for t, run in zip(TICKS, parse(line), strict=True):
                    require(
                        run["q"][: t + 1] == ref["q"][: t + 1]
                        and run["truth"][:t] == ref["truth"][:t]
                        and run["writes"][:t] == ref["writes"][:t],
                        "other_condition",
                    )
                    if str(t) in row["recoveries"]:
                        require(run == row["recoveries"][str(t)], "switch_mismatch")
                    if audit.physics(case, run, t) == "success":
                        curves[case.family][t - 1] += 1
                        successful.append(t)
                windows.append(successful)
                if bad is None:
                    continue
                tally["failed"] += 1
                # An alarm before the force's first possible observation is blind.
                first_visible = case.force[0] + 1 if case.force else 1
                possible = [t for t in successful if t >= first_visible]
                tally["recoverable"] += bool(possible)
                tally["holes"] += bool(
                    possible and len(possible) < possible[-1] - possible[0] + 1
                )
                for name in ("separate", *sandbox.CONTENDERS):
                    t = row["exits"][name]["tick"]
                    tally[name + "_in_window"] += t in possible
                    tally[name + "_too_late"] += bool(possible and t > possible[-1])
                    tally[name + "_other_miss"] += bool(
                        possible and t not in possible and t <= possible[-1]
                    )
                    tally[name + "_blind"] += t < first_visible
    return dict(
        arms=len(windows) * len(TICKS),
        signature=digest(canonical(windows)),
        statistics=stats,
        ticks_ms=[t * 50 for t in TICKS],
        fixed_successes=curves,
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    cli.add_argument("source", type=Path)
    cli.add_argument("sdk", choices=design.SDKS)
    args = cli.parse_args()
    test(args.folder, args.source, args.sdk)
