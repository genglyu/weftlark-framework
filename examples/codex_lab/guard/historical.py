"""Replay the prior 1,280 pairs and 140 blocks. No fresh actuations or labels."""

import argparse
import json
from collections import Counter
from dataclasses import asdict
from pathlib import Path

from examples.authoring import judge, study
from weftlark.lock import Archive, canonical, parse, require

from .. import audit_relearn, native, package, relearn, watch
from . import audit, decisions, design, motion, sandbox


def choices(store, row, procs):
    packet, expected = native.fixture(store, row)
    data = parse(packet)
    samples = data["samples"]
    goal = data["goal"]
    control = decisions.commands(data["table"], goal)
    require(control[: row["commands"]] == expected["writes"], "different_schedule")
    answers = decisions.observe(procs, goal, control, samples)
    verified = audit.rule_results(goal, samples, answers)
    for method in decisions.RULES:
        end, equal = decisions.select(method, goal, samples, answers)
        require(verified[method] == asdict(end) | dict(equal=equal), "different_decision")
    require(
        verified["original"]["tick"] == row["commands"]
        and verified["original"]["reason"] == expected["request"],
        "other_history",
    )
    return verified


def alarms(prior, root, procs):
    # Even if a reference was cut short, the recorded violation cannot be undone.
    # Therefore success on the complete trajectory is known in this particular set.
    stats = {rule: Counter() for rule in decisions.RULES}
    for sdk in design.SDKS:
        for _, _, store, row, controlled in watch.series(prior, root, sdk):
            actual = parse(store.read(row["evidence"]))["truth"]
            goal = row["scene"]["goal"]
            bad = audit.actual_fail(actual, goal)
            require((bad is None) == (row["result"] == "success"), "ambiguous_reference")
            methods = choices(store, row, procs)
            require(
                methods["projection"]["tick"] == len(controlled["writes"])
                and methods["projection"]["reason"] == controlled["request"],
                "wrong_control",
            )
            for key, d in methods.items():
                i = d["tick"]
                count = stats[key]
                count["n"] += 1
                count["false_stop"] += i < 20 and bad is None
                count["early"] += bad is not None and i < 20 and i < bad
                count["late"] += bad is not None and i < 20 and i >= bad
                count["miss"] += bad is not None and i == 20
                count[motion.outcome(judge.grade(actual[:i], goal))] += 1
    require(
        stats["original"]["n"] == 1280
        and stats["original"]["miss"] == 9
        and stats["projection"]["false_stop"] == 26
        and stats["projection"]["miss"] == 0,
        "other_archive",
    )
    return stats


def practice(prior, root, procs):
    paired = []
    for sdk in design.SDKS:
        events, _, _ = relearn.study_one(prior, root, sdk)
        folder = root / sdk / "budget"
        store = Archive(folder / "objects")
        rows = study.load(folder, "extra.json")
        for i, (offset, active, model, old, new) in enumerate(events):
            key = f"budget.{sdk}.block.{i}.trigger.0"
            methods = choices(store, rows[key], procs)
            for rule, record in methods.items():
                if rule in active:
                    require(active[rule] == record["practice"], "different_warning")
                active[rule] = record["practice"]
                active[rule + "_equal"] = record["equal"]
            paired.append((offset, active, model, old, new))
    result = {
        k: audit_relearn.describe(paired, k)
        for k in ("frozen", "always", *decisions.RULES, *(s + "_equal" for s in procs))
    }
    old = study.load(package.FIXTURE, "relearn.json")["methods"]
    for k in ("original", "projection", "motion", "frozen", "always"):
        require(result[k] == old[k], "changed_reference")
    require(result["separate"] == old["projection"], "inconsistent_warning")
    return result


def summarize(prior, pairs, blocks):
    design.memories(prior)
    with sandbox.group() as procs:
        return dict(alarms=alarms(prior, pairs, procs), practice=practice(prior, blocks, procs))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for key in ("prior", "pairs", "blocks"):
        cli.add_argument(key, type=Path)
    cli.add_argument("--compare", type=Path)
    args = cli.parse_args()
    report = summarize(args.prior, args.pairs, args.blocks)
    if args.compare:
        require(
            canonical(report) == canonical(parse(args.compare.read_bytes())), "changed_replay"
        )
    print(json.dumps(report, sort_keys=True, indent=2))
