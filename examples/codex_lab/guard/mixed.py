"""Secondary paired stress test, specified after all strong pulses caused failure."""

import argparse
import gzip
import json
from collections import Counter, defaultdict
from pathlib import Path

from examples.authoring import bench
from weftlark.lock import canonical, digest, parse, require

from . import audit, design, first, future, sandbox, scores

GOALS = ((-4700, 3200), (11200, -9300), (-14800, -13900))
SHIFTS = (0, -17, 17, -32, 32)
TICKS = (4, 14)
FORCES = (-3, 3, -12, 12)


def cases(sdk):
    for group in range(len(design.CENTERS)):
        for offset in SHIFTS:
            for goal in GOALS:
                yield design.Case(sdk, group, offset, goal)
                for t in TICKS:
                    for mn in FORCES:
                        yield design.Case(sdk, group, offset, goal, (t, 0, mn))


def run(root, sdk, source):
    tables = design.memories()[sdk]
    bench.setup(source, sdk)
    with (
        sandbox.group() as procs,
        gzip.open(root / f"{sdk}.jsonl.gz", "xb", compresslevel=2) as out,
    ):
        for i, case in enumerate(cases(sdk)):
            row = first.one(case, tables[case.group], procs, None)
            out.write(canonical(row) + b"\n")
            if (i + 1) % 270 == 0:
                print(sdk, i + 1, "secondary actions", flush=True)


def verified(root, sdk):
    tables = design.memories()[sdk]
    with gzip.open(root / f"{sdk}.jsonl.gz", "rb") as f:
        for case, line in zip(cases(sdk), f, strict=True):
            row = parse(line)
            ref = row["reference"]
            audit.physics(case, ref)
            require(
                ref["writes"] == audit.scheduled(case, tables[case.group])
                and row["exits"] == audit.rule_results(case.goal, ref["q"], row["answers"]),
                "wrong_secondary_record",
            )
            if not case.force:
                original = ref
                decisions_before = row["answers"]
            else:
                n = case.force[0] + 1
                require(
                    ref["q"][:n] == original["q"][:n]
                    and all(
                        row["answers"][s][:n] == decisions_before[s][:n]
                        for s in sandbox.CONTENDERS
                    ),
                    "premature_signal",
                )
            require(
                row["recoveries"].keys()
                == {str(d["tick"]) for d in row["exits"].values() if d["tick"] < 20},
                "missing_handover",
            )
            for t, trial in row["recoveries"].items():
                k = int(t)
                audit.physics(case, trial, k)
                require(
                    trial["q"][: k + 1] == ref["q"][: k + 1]
                    and trial["writes"][:k] == ref["writes"][:k]
                    and trial["truth"][:k] == ref["truth"][:k],
                    "changed_prefix",
                )
            yield case, row


def stress(group, records):
    controls = {}
    subsets = defaultdict(list)
    tallies = {s: Counter() for s in ("separate", *sandbox.CONTENDERS)}
    for case, row in group:
        key = case.block, case.goal
        if not case.force:
            controls[key] = row
            subsets["unforced"].append((case, row))
            continue
        tick, _, mn = case.force
        subsets["pulse"].append((case, row))
        subsets[f"{abs(mn)}mN_{50 * tick}ms"].append((case, row))
        subsets["shifted" if case.shift else "nominal"].append((case, row))
        for name, tally in tallies.items():
            when, bad, _, out = scores.result(case, row, name)
            old = controls[key]
            prior, prior_bad, _, _ = scores.result(case, old, name)
            tally["interrupted_before_visible"] += when <= tick
            tally["failed_only_with_force"] += bad is not None and prior_bad is None
            tally["rescued_after_visible"] += (
                bad is not None and prior_bad is None and when > tick and out == "success"
            )
            tally["both_pass"] += bad is None and prior_bad is None
            tally["new_false_alarm"] += (
                bad is None and prior_bad is None and when < 20 and prior == 20
            )
    require(
        len(controls) == 300 and len(subsets["pulse"]) == 2400,
        "wrong_denominator",
    )
    return dict(
        paired=tallies,
        all=scores.compare(subsets.pop("pulse"), records),
        contrasts={key: scores.compact(value, records) for key, value in subsets.items()},
    )


def summary(root, primary):
    rows = []
    records = {}
    for sdk in design.SDKS:
        rows.extend(verified(root, sdk))
        records.update(future.run(primary, sdk)[0])
    require(len({c for c, _ in rows}) == 2700 and len({c.block for c, _ in rows}) == 100)
    return dict(
        program=digest(Path(__file__).read_bytes()),
        exits=digest(canonical([r["exits"] for _, r in rows])),
        handovers=sum(len(r["recoveries"]) for _, r in rows),
        **stress(rows, records),
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    inputs = cli.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--source", type=Path)
    inputs.add_argument("--primary", type=Path)
    cli.add_argument("--sdk", choices=design.SDKS)
    cli.add_argument("--compare", type=Path)
    args = cli.parse_args()
    if args.source:
        require(args.sdk is not None, "missing_sdk")
        run(args.root, args.sdk, args.source)
    else:
        report = summary(args.root, args.primary)
        if args.compare:
            require(
                canonical(report) == canonical(parse(args.compare.read_bytes())),
                "changed_comparison",
            )
        print(json.dumps(report, sort_keys=True, indent=2))
