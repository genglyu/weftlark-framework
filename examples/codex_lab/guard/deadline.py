"""Compare the identical alarm stream with and without a handover time check."""

import argparse
import gzip
import json
from collections import Counter, defaultdict
from pathlib import Path

from examples.authoring import bench
from weftlark.lock import canonical, digest, parse, require

from . import audit, design, first, motion, sandbox

GOALS = ((6700, -5200), (-13700, 12600))
SHIFTS = (0, -27, 27)
DELAYS = (1, 2, 4)
POLICIES = ("separate", *sandbox.CONTENDERS)


def cases(sdk):
    for group in range(len(design.CENTERS)):
        for shift in SHIFTS:
            for goal in GOALS:
                yield design.Case(sdk, group, shift, goal)
                for t in (13, 14, 15):
                    for magnitude in (-6, 6, -16, 16):
                        yield design.Case(sdk, group, shift, goal, (t, 1, magnitude))


def primary(root, sdk):
    return [p for p in first.read(root, sdk) if p[0].family in ("load", "pulse")]


def alternate(case, row):
    schedule = row["reference"]["writes"]
    ticks = {d["tick"] for k, d in row["exits"].items() if k in POLICIES and d["tick"] < 20}
    return {
        str(delay): {
            str(t): motion.simulate(case, schedule, switch=t, delay=delay)
            for t in sorted(ticks)
        }
        for delay in DELAYS[1:]
    }


def run(target, root, source, sdk):
    bench.setup(source, sdk)
    tables = design.memories()[sdk]
    with (
        gzip.open(target / f"{sdk}.jsonl.gz", "xb", compresslevel=2) as file,
        sandbox.group() as workers,
    ):
        for case, row in primary(root, sdk):
            file.write(canonical([None, alternate(case, row)]) + b"\n")
        for case in cases(sdk):
            row = first.one(case, tables[case.group], workers, None)
            file.write(canonical([row, alternate(case, row)]) + b"\n")


def adjudicate(exit_info, delay):
    """Only a discretionary handover is redirected to the existing host."""
    require(delay in DELAYS, "unregistered_delay")
    return exit_info["reason"] != "monitor" or (17 - exit_info["tick"] - delay >= 2)


def verified(target, root, sdk):
    from itertools import chain

    tables = design.memories()[sdk]
    inputs = chain(primary(root, sdk), ((c, None) for c in cases(sdk)))
    with gzip.open(target / f"{sdk}.jsonl.gz", "rb") as file:
        for (case, previous), data in zip(inputs, file, strict=True):
            new, other = parse(data)
            require((previous is None) != (new is None), "unexpected_case")
            row = previous or new
            ref = row["reference"]
            base = audit.physics(case, ref)
            decisions = audit.rule_results(case.goal, ref["q"], row["answers"])
            require(
                decisions == row["exits"]
                and ref["writes"] == audit.scheduled(case, tables[case.group])
                and row["recoveries"].keys()
                == {str(e["tick"]) for e in decisions.values() if e["tick"] < 20}
                and other.keys() == {str(d) for d in DELAYS[1:]},
                "unexpected_controller",
            )
            if new is not None:
                if case.force is None:
                    quiet = row
                    quiet_result = base
                else:
                    n = case.force[0] + 1
                    require(
                        ref["q"][:n] == quiet["reference"]["q"][:n]
                        and all(
                            row["answers"][k][:n] == quiet["answers"][k][:n]
                            for k in sandbox.CONTENDERS
                        ),
                        "observation_before_force",
                    )
            outcomes = {}
            for d in DELAYS:
                arms = row["recoveries"] if d == 1 else other[str(d)]
                if d != 1:
                    require(
                        arms.keys()
                        == {
                            str(e["tick"])
                            for k, e in decisions.items()
                            if k in POLICIES and e["tick"] < 20
                        },
                        "missing_arm",
                    )
                out = {20: base}
                for key, trial in arms.items():
                    t = int(key)
                    require(
                        trial["q"][: t + 1] == ref["q"][: t + 1]
                        and trial["truth"][:t] == ref["truth"][:t]
                        and trial["writes"][:t] == ref["writes"][:t],
                        "other_prefix",
                    )
                    out[t] = audit.physics(case, trial, t, delay=d)
                outcomes[d] = out
            yield (
                case,
                previous is not None,
                decisions,
                outcomes,
                quiet_result if new is not None else None,
            )


def count(totals, decisions, outcome, name, delay, visible, before):
    host = decisions["separate"]["tick"]
    choice = decisions[name]
    t = choice["tick"]
    old = outcome[20] == "success"
    direct = outcome[t] == "success"
    keep = adjudicate(choice, delay)
    actual = t if keep else host
    final = outcome[actual] == "success"
    require(actual <= host and (keep or t < host), "ignored_mandatory_exit")
    totals["n"] += 1
    totals["old"] += old
    totals["requests"] += t < 20
    totals["alarms_only"] += not keep
    totals["immediate"] += direct
    totals["immediate_gains"] += direct and not old
    totals["immediate_losses"] += old and not direct
    totals["immediate_false"] += old and t < 20
    totals["switches"] += actual < 20
    totals["screened"] += final
    totals["screened_gains"] += final and not old
    totals["screened_losses"] += old and not final
    totals["screened_false"] += old and actual < 20
    totals["missed_rescues"] += direct and not final and not old
    totals["retained_success"] += old and not direct and final
    totals["immediate_unknown"] += outcome[t] == "unknown"
    totals["screened_unknown"] += outcome[actual] == "unknown"
    if visible is not None and before == "success" and not old:
        totals["due_to_pulse"] += 1
        totals["newly_rescued"] += direct and t >= visible
        totals["newly_rescued_screened"] += final and actual >= visible


def summarize(target, root):
    groups = defaultdict(
        lambda: {str(50 * d): {k: Counter() for k in POLICIES} for d in DELAYS}
    )
    n = Counter()
    signature = []
    for sdk in design.SDKS:
        for c, previous, decisions, outcomes, before in verified(target, root, sdk):
            if previous:
                keys = [c.family]
            elif not c.force:
                keys = ["unforced"]
            else:
                keys = ["test", "shifted" if c.shift else "nominal", str(c.force[0] * 50)]
            n["previous" if previous else "new"] += 1
            n["extra_handovers"] += sum(
                len(v) - 1 for d, v in outcomes.items() if not previous or d != 1
            )
            signature.append([decisions, [sorted(v.items()) for v in outcomes.values()]])
            for key in keys:
                for delay, outcome in outcomes.items():
                    for name in POLICIES:
                        count(
                            groups[key][str(delay * 50)][name],
                            decisions,
                            outcome,
                            name,
                            delay,
                            c.force[0] + 1 if c.force else None,
                            before,
                        )
    require(n["previous"] == 1020 and n["new"] == 1560, "wrong_case_counts")
    for bins in groups.values():
        for names in bins.values():
            for t in names.values():
                require(
                    t["immediate"] == t["old"] + t["immediate_gains"] - t["immediate_losses"]
                    and t["screened"] == t["old"] + t["screened_gains"] - t["screened_losses"]
                    and t["screened"]
                    == t["immediate"] + t["retained_success"] - t["missed_rescues"],
                    "wrong_handover_total",
                )
    return dict(counts=n, signature=digest(canonical(signature)), groups=groups)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("target", type=Path)
    cli.add_argument("root", type=Path)
    cli.add_argument("--source", type=Path)
    cli.add_argument("--sdk", choices=design.SDKS)
    cli.add_argument("--compare", type=Path)
    args = cli.parse_args()
    if args.source:
        require(args.sdk and not args.compare, "must_run_one_sdk")
        run(args.target, args.root, args.source, args.sdk)
    else:
        require(args.sdk is None, "check_all_sdks")
        report = summarize(args.target, args.root)
        if args.compare:
            require(
                canonical(report) == canonical(parse(args.compare.read_bytes())), "changed_test"
            )
        print(json.dumps(report, sort_keys=True, indent=2))
