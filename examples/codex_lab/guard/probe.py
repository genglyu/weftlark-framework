"""Secondary analysis of one paid check before the rest of practice.

The check reuses the first identification trace. A later condition belongs
only to the referee. The matcher gets two signed commands and four readings.
"""

import argparse
import json
from collections import Counter
from pathlib import Path

from examples.authoring import plan, policy
from weftlark.lock import canonical, digest, parse, require

from .. import budget, relearn, stopping, versions
from . import design, first, future, sandbox, scores


def confirm(previous, reading):
    return versions.matches(previous, reading, 2)


def evidence(prior, root, sdk):
    history = budget.Extra(prior / sdk, sdk, None)
    reference = stopping.design(sdk)["groups"]
    original = {}
    for j, entry in enumerate(reference):
        trial = history.play(f"study.{j}.scan", policy.BASELINE, entry["practice"])[0]
        original[j] = versions.measure(history.store, trial)

    new = budget.Extra(root / sdk, sdk, None)
    matches = {}
    counts = Counter()
    cases = (
        c for c in first.conditions(sdk) if c.family == "load" and c.goal == design.FIRST[0]
    )
    for i, case in enumerate(cases):
        scenes = [plan.scene(case.load, *target) for target in relearn.SCANS]
        sample = new.play(f"judge.{i}.scan", policy.BASELINE, scenes)[0]
        response = versions.measure(new.store, sample)
        same = confirm(original[case.group], response)
        matches[case.block] = same
        counts["probes"] += 1
        counts[sample["result"]] += 1
        counts["compatible"] += same
        counts["incompatible_at_center"] += not same and case.shift == 0
        counts["compatible_after_shift"] += same and case.shift != 0
    return matches, counts


def request(decision, mode):
    require(mode in ("on_practice", "on_either", "always"), "invalid_probe_condition")
    return (
        mode == "always"
        or decision["practice"]
        or (mode == "on_either" and decision["tick"] < 20)
    )


def assess(rows, records, matches, slot, mode, returned=False):
    decisions = []
    probes = 0
    for case, row in rows:
        ask = request(row["exits"][slot], mode)
        probes += ask
        key = (case.sdk, case.group, 0) if returned else case.block
        practice = ask and not matches[key]
        decisions.append((case, {"exits": {"check": dict(practice=practice)}}))
    after = scores.next_tasks(decisions, records, "check", returned=returned)
    fields = ("n", "tasks", "triggered", "unneeded", "missed_blocks", "success")
    return dict(
        probes=probes,
        # Continuing practice reuses the scan, cancellation pays for it once.
        total_cost=after["cost"] + probes - after["triggered"],
        **{k: after[k] for k in fields},
    )


def summarize(prior, root):
    design.memories(prior)
    matches, counts = {}, Counter()
    rows, records = [], {}
    for sdk in design.SDKS:
        flags, counter = evidence(prior, root, sdk)
        matches.update(flags)
        counts.update(counter)
        rows.extend(first.read(root, sdk))
        records.update(future.run(root, sdk)[0])
    require(matches.keys() == records.keys() and counts["probes"] == 220, "missing_probe")
    values = {}
    for group in ("load", "pulse", "returned"):
        returned = group == "returned"
        items = [
            (c, r)
            for c, r in rows
            if (c.family == "load" and c.shift if returned else c.family == group)
        ]
        values[group] = dict(
            always=assess(items, records, matches, "separate", "always", returned)
        )
        for mode in ("on_practice", "on_either"):
            values[group][mode] = {
                name: assess(items, records, matches, name, mode, returned)
                for name in ("separate", *sandbox.CONTENDERS)
            }
    signature = digest(canonical(list(matches.items())))
    return dict(pairs=counts, signature=signature, **values)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("prior", type=Path)
    cli.add_argument("root", type=Path)
    cli.add_argument("--compare", type=Path)
    args = cli.parse_args()
    report = summarize(args.prior, args.root)
    if args.compare:
        require(
            canonical(report) == canonical(parse(args.compare.read_bytes())), "changed_probe"
        )
    print(json.dumps(report, sort_keys=True, indent=2))
