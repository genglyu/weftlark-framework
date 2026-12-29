"""Freeze paired first-action choices *before* sampling or scoring future tasks."""

import argparse
from dataclasses import asdict
from pathlib import Path

from examples.authoring import bench, judge, policy, study
from weftlark.lock import canonical, digest, require

from .. import watch
from . import backup, brief, decisions, design, motion, repair, sandbox


def conditions(sdk):
    return [case for case in design.cases() if case.sdk == sdk]


def frozen(sdk):
    require(
        tuple(k.removesuffix("1") for k in decisions.RULES) == design.RULES,
        "other_contenders",
    )
    modules = (
        backup,
        decisions,
        design,
        motion,
        sandbox,
        brief,
        repair,
        bench,
        judge,
        policy,
        watch,
    )
    files = [Path(m.__file__) for m in modules] + [Path(__file__)]
    files.append(Path(__file__).with_name("worker.py"))
    return dict(
        cases=[asdict(c) for c in conditions(sdk)],
        rules=list(decisions.RULES),
        memories=digest(canonical(design.memories())),
        delivered={slot: digest(sandbox.source(slot)) for slot in sandbox.CONTENDERS},
        implementation={p.name: digest(p.read_bytes()) for p in files},
        engine=motion.mujoco.__version__,
        handover=design.HANDOVER,
    )


def one(case, table, workers, timings):
    schedule = decisions.commands(table, case.goal)
    ref = motion.simulate(case, schedule)
    answers = decisions.observe(workers, case.goal, schedule, ref["q"], timings)
    exits = {}
    recoveries = {}
    for rule in decisions.RULES:
        stop, equal = decisions.select(rule, case.goal, ref["q"], answers)
        exits[rule] = asdict(stop) | dict(equal=equal)
        if stop.interrupted and str(stop.tick) not in recoveries:
            run = motion.simulate(case, schedule, switch=stop.tick)
            require(
                run["q"][: stop.tick + 1] == ref["q"][: stop.tick + 1]
                and run["truth"][: stop.tick] == ref["truth"][: stop.tick]
                and run["writes"][: stop.tick] == schedule[: stop.tick],
                "different_prefix",
            )
            recoveries[str(stop.tick)] = run
    return dict(reference=ref, answers=answers, exits=exits, recoveries=recoveries)


def save(root, sdk, source):
    folder = root / sdk
    folder.mkdir()
    tables = design.memories()[sdk]
    study.save(folder, "design.json", frozen(sdk))
    bench.setup(source, sdk)
    timings = {slot: [] for slot in sandbox.CONTENDERS}
    rows = []
    with sandbox.group() as workers:
        for i, case in enumerate(conditions(sdk)):
            rows.append(one(case, tables[case.group], workers, timings))
            if (i + 1) % 105 == 0:
                print(sdk, i + 1, "first actions", flush=True)
    study.save(folder, "first.json", rows)
    study.save(folder, "cpu_ns.json", timings)


def read(root, sdk):
    folder = root / sdk
    require(
        canonical(study.load(folder, "design.json")) == canonical(frozen(sdk)),
        "changed_first_design",
    )
    rows = study.load(folder, "first.json")
    return list(zip(conditions(sdk), rows, strict=True))


def signature(root):
    return {
        s: digest(canonical([row["exits"] for _, row in read(root, s)])) for s in design.SDKS
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("source", type=Path)
    cli.add_argument("sdk", choices=design.SDKS)
    args = cli.parse_args()
    save(args.root, args.sdk, args.source)
