"""Paired one-frame sensor errors indistinguishable from the start of real impulses."""

import argparse
import gzip
import json
from collections import Counter, defaultdict
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

from examples.authoring import bench
from weftlark.lock import canonical, digest, parse, require

from . import audit, design, first, motion, sandbox

SLOTS = ("separate", *sandbox.CONTENDERS)


def pairs(root, sdk):
    records = dict(first.read(root, sdk))
    for c, r in records.items():
        if c.family == "pulse":
            original = design.Case(sdk, c.group, 0, c.goal)
            yield c, r, original, records[original]


def glitch(reference, pulse, t):
    """Only the sensor in this single-process simulation gets a one-tick offset."""
    q, shifted = reference["reference"]["q"], pulse["reference"]["q"]
    require(q[:t] == shifted[:t] and q[t] != shifted[t], "unmatched_pulse")
    biases = [[0, 0] for _ in range(20)]
    biases[t] = [a - b for a, b in zip(shifted[t], q[t], strict=True)]
    return patch.object(motion, "offsets", return_value=biases)


def confirmed(slot, row):
    if slot == "separate":
        e = row["exits"][slot]
        return (e["tick"], e["practice"])
    host = row["exits"]["separate"]["tick"]
    flags = row["answers"][slot]
    for t in range(1, len(flags)):
        if flags[t - 1][0] and flags[t][0]:
            return t, flags[t][1]
    return host, flags[-1][1]


def additional(c, row):
    result = {}
    for name in SLOTS:
        t, _ = confirmed(name, row)
        if t < 20 and str(t) not in row["recoveries"] and str(t) not in result:
            result[str(t)] = motion.simulate(c, row["reference"]["writes"], switch=t)
    return result


def run(target, root, source, sdk):
    bench.setup(source, sdk)
    tables = design.memories()[sdk]
    with (
        gzip.open(target / f"{sdk}.jsonl.gz", "xb", compresslevel=2) as f,
        sandbox.group() as workers,
    ):
        for case, pulse, c, normal in pairs(root, sdk):
            more = additional(case, pulse)
            with glitch(normal, pulse, case.force[0] + 1):
                row = first.one(c, tables[c.group], workers, None)
                extras = additional(c, row)
            f.write(canonical([more, row, extras]) + b"\n")


def verify(c, row, more):
    ref = row["reference"]
    outcome = {20: audit.physics(c, ref)}
    exits = audit.rule_results(c.goal, ref["q"], row["answers"])
    require(row["exits"] == exits, "wrong_exit")
    actions = {}
    for name in SLOTS:
        initial = exits[name]
        decisions_for_slot = [(initial["tick"], initial["practice"]), confirmed(name, row)]
        if name != "separate":
            stream = row["answers"][name]
            both = [
                i + 1
                for i, (a, b) in enumerate(zip(stream[:-1], stream[1:], strict=True))
                if a[0] and b[0]
            ]
            hard = exits["separate"]["tick"]
            tick = min([hard, *both])
            require(
                decisions_for_slot[1] == (tick, stream[min(tick, 19)][1])
                and tick >= initial["tick"],
                "different_confirmation",
            )
        actions[name] = decisions_for_slot
    base = {str(e["tick"]) for e in exits.values() if e["tick"] < 20}
    added = {str(t) for pair in actions.values() for t, _ in pair if t < 20} - base
    require(row["recoveries"].keys() == base and more.keys() == added, "wrong_timing")
    for key, trial in (row["recoveries"] | more).items():
        t = int(key)
        require(
            trial["truth"][:t] == ref["truth"][:t]
            and trial["writes"][:t] == ref["writes"][:t]
            and trial["q"][: t + 1] == ref["q"][: t + 1],
            "other_history",
        )
        outcome[t] = audit.physics(c, trial, t)
    return actions, outcome


def count(totals, event, result, visible):
    t, practice = event
    require(t >= visible, "alarm_before_difference")
    ok = result[t] == "success"
    saved = result[20] == "success"
    totals["n"] += 1
    totals["on_first"] += t == visible
    totals["requests"] += t < 20
    totals["successful"] += ok
    totals["rescued"] += ok and not saved
    totals["false_stop"] += t < 20 and saved
    totals["lost"] += not ok and saved
    totals["unknown"] += result[t] == "unknown"
    totals["refit"] += practice


def summarize(target, root):
    outcomes = defaultdict(lambda: defaultdict(lambda: defaultdict(Counter)))
    totals = Counter()
    signatures = []
    for sdk in design.SDKS:
        with gzip.open(target / f"{sdk}.jsonl.gz", "rb") as f:
            for line, (case, pulse, c, normal) in zip(f, pairs(root, sdk), strict=True):
                extra, fault, more = parse(line)
                visible = case.force[0] + 1
                end = visible + 1
                before, after = normal["reference"], fault["reference"]
                require(
                    before["truth"] == after["truth"]
                    and before["writes"] == after["writes"] == pulse["reference"]["writes"]
                    and after["q"][:end] == pulse["reference"]["q"][:end]
                    and after["q"][end:] == before["q"][end:]
                    and all(
                        fault["answers"][s][:end] == pulse["answers"][s][:end]
                        for s in sandbox.CONTENDERS
                    ),
                    "unmatched_trace",
                )
                totals["pairs"] += 1
                totals["new_handover_trials"] += (
                    len(extra) + len(more) + len(fault["recoveries"])
                )
                for label, scene, row, trials in (
                    ("impulse", case, pulse, extra),
                    ("sensor", c, fault, more),
                ):
                    injection = (
                        glitch(normal, pulse, visible) if label == "sensor" else nullcontext()
                    )
                    with injection:
                        choices, scores = verify(scene, row, trials)
                    require(
                        scores[20] == ("failure" if label == "impulse" else "success"),
                        "wrong_counterfactual",
                    )
                    signatures.append([choices, sorted(scores.items())])
                    for slot, actions in choices.items():
                        for kind, event in zip(("immediate", "confirm"), actions, strict=True):
                            for key in (label, f"{label}_{visible * 50}ms"):
                                count(outcomes[key][kind][slot], event, scores, visible)
    require(totals["pairs"] == 360, "different_count")
    for k in SLOTS:
        for mode in ("immediate", "confirm"):
            left = outcomes["impulse"][mode][k]["on_first"]
            right = outcomes["sensor"][mode][k]["on_first"]
            require(left == right, "first_decision_leak")
    return dict(counts=totals, signature=digest(canonical(signatures)), policies=outcomes)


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
