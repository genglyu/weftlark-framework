"""Paired sensor histories for the predeclared corroboration experiment.

This is an offline simulation. The primary channel and the observation used
by the backup are never replaced. Only the optional second opinion changes.
"""

import argparse
import gzip
import json
from collections import Counter, defaultdict
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

from examples.authoring import bench
from weftlark.lock import canonical, digest, parse, require

from . import audit, corroborate, design, first, inspection, motion, sandbox, transient

GOALS = ((5900, -7600), (-12800, 13700))
PULSES = ((5, 1, 24), (10, 0, 40), (14, 1, 16))
DENOMINATORS = {
    "load": 660,
    "nominal": 40,
    **{
        f"{prefix}_{condition}": n
        for prefix, n in (("single", 360), ("double", 240))
        for condition in ("force", "masked", "sensor", "shared")
    },
}


def fresh(sdk):
    for index in range(len(design.CENTERS)):
        for goal in GOALS:
            c = design.Case(sdk, index, 0, goal)
            for tick, axis, amount in PULSES:
                for sign in (-1, 1):
                    yield c, design.Case(sdk, index, 0, goal, (tick, axis, sign * amount))


def substitute(normal, force, start, count):
    """Only simulated measurements are exchanged, never a physical state."""
    require(
        len(normal) == len(force) == 20
        and count in (1, 2)
        and 0 < start <= 17 - count
        and normal[:start] == force[:start]
        and normal[start] != force[start],
        "different_initial_history",
    )
    return normal[:start] + force[start : start + count] + normal[start + count :]


def biases(primary, modified):
    return [
        [u - v for u, v in zip(a, b, strict=True)]
        for a, b in zip(modified, primary, strict=True)
    ]


def opinions(case, row, backup_q, workers, known):
    """All paired histories share a goal. Reuse only identical inputs for the same program."""
    ref = row["reference"]
    schedule, q = ref["writes"], ref["q"]
    require(len(q) == len(backup_q) == 20, "bad_channels")
    memo = {}
    requests = {}
    for slot, proc in workers.items():

        def review(start, t, name=slot, worker=proc):
            require(0 <= start <= t < 20, "invalid_review_interval")
            alt = q[:start] + backup_q[start : t + 1]
            for saved in (row, *known):
                samples = saved["reference"]
                if (
                    schedule == samples["writes"]
                    and samples["q"][: t + 1] == alt
                    and len(saved["answers"][name]) > t
                ):
                    return saved["answers"][name][t][0]
            packet = sandbox.packet(case.goal, schedule, alt)
            key = (name, packet)
            if key not in memo:
                memo[key] = sandbox.call(worker, packet)[0]
            return memo[key]

        choices = corroborate.assess(case.goal, q, row["answers"][slot], review)
        primary = row["exits"][slot]
        require(
            (choices["immediate"].tick, choices["immediate"].practice)
            == (primary["tick"], primary["practice"])
            and (choices["repeat"].tick, choices["repeat"].practice)
            == transient.confirmed(slot, row),
            "changed_baseline",
        )
        hard = row["exits"]["separate"]["tick"]
        for mode, choice in choices.items():
            _, wait = corroborate.MODES[mode]
            require(
                primary["tick"] <= choice.tick <= hard
                and choice.read <= choice.acquired <= min(choice.tick + 1, 20),
                "impossible_choice",
            )
            if q == backup_q:
                check = choices["repeat" if wait else "immediate"]
                require(
                    (choice.tick, choice.practice) == (check.tick, check.practice),
                    "same_channel_mismatch",
                )
        requests[slot] = choices
    return requests, len(memo)


def tally(count, decision, status, before, later):
    old_ok = before == "success"
    ok = status == "success"
    count["n"] += 1
    count["old"] += old_ok
    count["attention"] += decision.opened is not None
    count["disputed"] += decision.disputed
    count["queries"] += decision.queries
    count["read"] += decision.read
    count["acquired"] += decision.acquired
    count["predicted_stop"] += decision.cause == "forecast"
    count["stops"] += decision.tick < 20
    count["false_stop"] += old_ok and decision.tick < 20
    count["rescued"] += ok and not old_ok
    count["lost"] += old_ok and not ok
    count["success"] += ok
    count["unknown"] += status == "unknown"
    count["refit"] += decision.practice
    count["later"] += later[int(decision.practice)]
    count["cost"] += decision.practice * later[2]


class Recorder:
    def __init__(self, tables, later, workers, stream, creating):
        self.tables = tables
        self.later = later
        self.workers = workers
        self.stream = stream
        self.creating = creating
        self.totals = Counter()
        self.signatures = []
        self.results = defaultdict(Counter)

    def trial(self, case, original, channels, known=(), offsets=None):
        """Count a physical branch once even if several decisions lead to it."""
        saved = {} if self.creating else parse(next(self.stream))
        if original is None:
            row = (
                first.one(case, self.tables[case.group], self.workers, None)
                if self.creating
                else saved["trial"]
            )
            self.totals["new_reference"] += 1
            self.totals["new_first_arms"] += len(row["recoveries"])
        else:
            row = original
        ref = row["reference"]
        base = audit.physics(case, ref)
        require(
            base != "unknown"
            and ref["writes"] == audit.scheduled(case, self.tables[case.group])
            and row["exits"] == audit.rule_results(case.goal, ref["q"], row["answers"])
            and {str(e["tick"]) for e in row["exits"].values() if e["tick"] < 20}
            == row["recoveries"].keys(),
            "changed_primary",
        )
        if not self.creating:
            # Check even the cached votes against the frozen, isolated programs.
            for slot, worker in self.workers.items():
                replies = row["answers"][slot]
                for t in reversed(range(len(replies))):
                    packet = sandbox.packet(case.goal, ref["writes"], ref["q"][: t + 1])
                    require(sandbox.call(worker, packet)[:2] == replies[t], "different_vote")
        if callable(channels):
            channels = channels(ref["q"])
        if offsets is not None:
            require(
                known[0]["reference"]["truth"] == ref["truth"] and ref["q"] == offsets,
                "injection_changed_motion",
            )
        decisions = {}
        ticks = set()
        for label, second in channels.items():
            choices, nn = opinions(
                case, row, ref["q"] if second is None else second, self.workers, known
            )
            self.totals["new_review_inputs"] += nn
            decisions[label] = choices
            for policies in choices.values():
                ticks.update(d.tick for d in policies.values() if d.tick < 20)
        add = ticks - set(map(int, row["recoveries"]))
        novel = (
            {str(t): motion.simulate(case, ref["writes"], t) for t in sorted(add)}
            if self.creating
            else saved["extras"]
        )
        self.totals["new_switches"] += len(add)
        require(set(map(int, novel)) == add, "missing_arm")
        grades = {20: base}
        for key, run in (row["recoveries"] | novel).items():
            tick = int(key)
            require(
                run["q"][: tick + 1] == ref["q"][: tick + 1]
                and run["truth"][:tick] == ref["truth"][:tick]
                and run["writes"][:tick] == ref["writes"][:tick],
                "changed_prefix",
            )
            grades[tick] = audit.physics(case, run, tick)
        hand = row["exits"]["separate"]
        manual = corroborate.Decision(
            hand["tick"], hand["practice"], hand["reason"] or "completed", None, 0, 0, 0, False
        )
        exits = {}
        for label, slots in decisions.items():
            slots["separate"] = {"hand": manual}
            exits[label] = {}
            for slot, methods in slots.items():
                exits[label][slot] = {}
                for mode, result in methods.items():
                    tally(
                        self.results[label, slot, mode],
                        result,
                        grades[result.tick],
                        base,
                        self.later[case.block],
                    )
                    exits[label][slot][mode] = asdict(result)
        trace = dict(
            case=asdict(case),
            decisions=exits,
            extras=novel,
            trial=row if original is None else None,
            source=digest(canonical(row)),
        )
        blob = canonical(trace)
        if self.creating:
            self.stream.write(blob + b"\n")
        else:
            require(canonical(saved) == blob, "changed_trace")
        self.signatures.append(digest(blob))
        return row


def matched(recorder, c, pulse_case, healthy, span, pulse=None, fault=None):
    require(c.block == pulse_case.block and c.goal == pulse_case.goal, "unpaired_goal")
    t = pulse_case.force[0] + 1
    good = healthy["reference"]["q"]
    name = "single" if span == 1 else "double"

    def impulse_channels(real):
        return {name + "_force": None, name + "_masked": substitute(real, good, t, span)}

    pulse = recorder.trial(pulse_case, pulse, impulse_channels, (healthy,))
    real = pulse["reference"]["q"]
    noisy = substitute(good, real, t, span)
    with patch.object(motion, "offsets", return_value=biases(good, noisy)):
        row = recorder.trial(
            c,
            fault,
            {name + "_sensor": good, name + "_shared": None},
            (healthy, pulse),
            noisy,
        )
    require(
        row["reference"]["q"][: t + span] == real[: t + span]
        and all(
            row["answers"][slot][: t + span] == pulse["answers"][slot][: t + span]
            for slot in recorder.workers
        ),
        "purported_difference_before_observation",
    )


def run(root, target, sdk, source=None):
    if source:
        bench.setup(source, sdk)
    tables = design.memories()[sdk]
    later = inspection.verified_later(root / sdk, sdk)
    with (
        gzip.open(target / (sdk + ".jsonl.gz"), "xb" if source else "rb") as stream,
        sandbox.group() as workers,
    ):
        recorder = Recorder(tables, later, workers, stream, bool(source))
        for case, row in first.read(root, sdk):
            if case.family == "load":
                recorder.trial(case, row, {"load": None})
        with gzip.open(root / "transient" / (sdk + ".jsonl.gz"), "rb") as data:
            for line, (p, pulse, c, healthy) in zip(
                data, transient.pairs(root, sdk), strict=True
            ):
                _, fault, _ = parse(line)
                matched(recorder, c, p, healthy, 1, pulse, fault)
        nominal = {}
        for c, p in fresh(sdk):
            if c not in nominal:
                nominal[c] = recorder.trial(c, None, {"nominal": None})
            matched(recorder, c, p, nominal[c], 2)
        if not source:
            require(not stream.read(1), "trailing_motion")
        return recorder


def summarize(root, target):
    histogram = defaultdict(Counter)
    totals = Counter()
    stamps = {}
    for sdk in design.SDKS:
        report = run(root, target, sdk)
        totals.update(report.totals)
        stamps[sdk] = digest(canonical(report.signatures))
        for key, count in report.results.items():
            histogram[key].update(count)
    require(
        set(histogram)
        == {
            (label, slot, rule)
            for label in DENOMINATORS
            for slot in transient.SLOTS
            for rule in (("hand",) if slot == "separate" else corroborate.MODES)
        },
        "missing_condition",
    )
    data = []
    for (label, slot, mode), count in sorted(histogram.items()):
        require(
            count["success"] == count["old"] + count["rescued"] - count["lost"]
            and count["n"] == DENOMINATORS[label],
            "incorrect_counts",
        )
        data.append(dict(group=label, slot=slot, rule=mode, **count))
    return dict(signatures=stamps, totals=totals, scores=data)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("target", type=Path)
    cli.add_argument("root", type=Path)
    cli.add_argument("--source", type=Path)
    cli.add_argument("--sdk", choices=design.SDKS)
    cli.add_argument("--compare", type=Path)
    args = cli.parse_args()
    if args.source:
        require(args.sdk and not args.compare, "one_sdk_required")
        rec = run(args.root, args.target, args.sdk, args.source)
        print(args.sdk, len(rec.signatures), "verified motion records", flush=True)
    else:
        require(not args.sdk, "verify_both_sdks")
        result = summarize(args.root, args.target)
        if args.compare:
            require(
                canonical(result) == canonical(parse(args.compare.read_bytes())), "other_report"
            )
        print(json.dumps(result, sort_keys=True))
