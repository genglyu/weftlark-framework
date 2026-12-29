"""From a successful replan to a versioned local transition on the simulated rail."""

import argparse
import json
from contextlib import ExitStack
from dataclasses import asdict, replace
from pathlib import Path

from weftlark.learning import History, export_git
from weftlark.lock import Archive, Refusal, canonical, parse, require
from weftlark.sim import qualification
from weftlark.sim.episode import Experiment
from weftlark.sim.evidence import Sensors
from weftlark.sim.gate import configuration
from weftlark.sim.matrix import CHECK_DRAG, cases
from weftlark.sim.mechanics import Fixture, MuJoCo
from weftlark.sim.rehearsal import describe
from weftlark.sim.skill import Habit, Program

from . import default_adapter
from .rehearsal import Bench

SEEDS = range(3141501, 3141509)
STEP = 1_000_000


def assess(domain, evidence):
    """Compare external bench declarations. No access to simulated hidden drag."""
    declared, rig = parse(domain), parse(evidence)
    if not isinstance(rig, dict) or not declared.keys() <= rig.keys():
        return "unknown"
    return (
        "pass"
        if all(canonical(v) == canonical(rig[k]) for k, v in declared.items())
        else "fail"
    )


def history(bench, plant):
    return History(
        Archive(bench.archive.root),
        bench.native.with_name("weftlark-learn"),
        subject="rail.push",
        world="simulation",
        domain=canonical(
            dict(
                plant=describe(plant),
                fixture="aligned.rail.v1",
                calibration="gauge.1",
                step=STEP,
                load_family="normal_and_heavy",
            )
        ),
    )


def condition(archive, setup):
    return archive.put(
        canonical(dict(fixture=asdict(setup.fixture), sensors=asdict(setup.instruments)))
    )


def evidence(row):
    return dict(run=row["run"], evidence=row["evidence"])


def assess_pair(old, new, heavy):
    if any(
        not r["physical"] or r["result"] != "success" or r["cause"] != "finished"
        for r in (old, new)
    ):
        return "fail"
    if old["requests"] != int(heavy) or old["local"] or new["queries"] or new["local"] != heavy:
        return "fail"
    return "pass" if heavy or new["writes"] == old["writes"] else "fail"


def select(bench, plant, model):
    h = history(bench, plant)
    config = configuration(Program.revision)
    base = bench.archive.publish(config, bench.artifacts(model, Program))
    first = h.append(h.packet("seed", base, previous=None, actor="installer", reason=b"normal"))
    discovery = Experiment(
        "practice.discover", Fixture(drag=45), Sensors(0, 0), Program("normal")
    )
    ref, row = bench.trial(plant, model, discovery, release=base)
    practice = [dict(group=condition(bench.archive, discovery), **evidence(row))]
    habit = qualification.candidate(ref)
    memory = canonical(asdict(habit))
    candidate = bench.archive.publish(
        config, bench.artifacts(model, Program, memory), parent=base
    )
    checks = []
    for drag in CHECK_DRAG:
        trial = replace(
            discovery, run=f"practice.test.{drag}", fixture=Fixture(drag=drag), habit=habit
        )
        record, result = bench.trial(
            plant, model, trial, plan=False, memory=memory, release=candidate
        )
        checks.append(record)
        practice.append(dict(group=condition(bench.archive, trial), **evidence(result)))
    card = qualification.retain(ref, checks)
    require(qualification.restore(card) == habit, "wrong_memory")

    pairs = []
    for seed in SEEDS:
        for case in cases(seed, STEP):
            if case.name in ("nominal", "heavy.review"):
                name = f"test.{seed}.{case.name}"
                setup = case.experiment(name, Program(habit.initial), None)
                pairs.append(
                    (condition(bench.archive, setup), setup, case.name == "heavy.review")
                )
    change = h.propose(
        first,
        candidate,
        part="memory",
        author="local.provider",
        method=canonical(
            dict(
                card=card,
                code=bench.archive.put(Path(qualification.__file__).read_bytes()),
                input="executed steps and measured encoder",
            )
        ),
        practice=practice,
        plan=canonical(
            dict(
                seeds=list(SEEDS),
                conditions=["nominal", "heavy.review"],
                rule="both succeed, no query by candidate, identical nominal write count",
                code=bench.archive.put(Path(__file__).read_bytes()),
            )
        ),
        holdout=[g for g, _, _ in pairs],
    )
    trials = []
    before = []
    after = []
    for group, setup, heavy in pairs:
        _, old = bench.trial(
            plant, model, replace(setup, run=setup.run + ".base"), plan=False, release=base
        )
        _, new = bench.trial(
            plant,
            model,
            replace(setup, run=setup.run + ".memory", habit=habit),
            plan=False,
            memory=memory,
            release=candidate,
        )
        before.append(old)
        after.append(new)
        trials.append(
            dict(
                group=group,
                before=evidence(old),
                after=evidence(new),
                finding=assess_pair(old, new, heavy),
            )
        )

    def totals(rows):
        return dict(
            n=len(rows),
            success=sum(r["result"] == "success" for r in rows),
            unknown=sum(r["result"] == "unknown" for r in rows),
            writes=sum(r["writes"] for r in rows),
            requests=sum(r["requests"] for r in rows),
            queries=sum(r["queries"] for r in rows),
            activations=sum(r["local"] for r in rows),
        )

    report = dict(
        before=totals(before), after=totals(after), excluded="other loads, engines and devices"
    )
    review = h.review(
        change, reviewer="rail.inspector", report=canonical(report), trials=trials
    )
    upgrade = h.append(
        h.packet(
            "promote",
            candidate,
            previous=first,
            review=review,
            actor="installer",
            reason=b"independent held-out checks",
        )
    )
    return base, candidate, upgrade, review, report, card


def activation(bench, plant, model, selection, evidence, run):
    # Reopen from disk and load exactly the selected memory. Fresh bindings in both directions.
    h = history(bench, plant)
    which = h.resolve(selection, evidence=evidence, assess=assess)
    ref = h.get(which)["artifacts"]["memory"]
    memory = h.archive.read(ref) if ref else None
    habit = Habit(**parse(memory)) if memory else None
    setup = Experiment(run, Fixture(drag=46), Sensors(0, 0), Program("normal"), habit=habit)
    return bench.trial(plant, model, setup, plan=False, release=which, memory=memory)[1]


def evaluate(path, native):
    with ExitStack() as stack:
        bench = Bench(path, stack, native)
        plant, model = MuJoCo(), MuJoCo()
        base, child, selected, review, report, card = select(bench, plant, model)
        h = history(bench, plant)
        rig = dict(
            plant=describe(plant),
            fixture="aligned.rail.v1",
            calibration="gauge.1",
            step=STEP,
            load_family="normal_and_heavy",
        )
        evidence = canonical(rig)
        adopted = activation(bench, plant, model, selected, evidence, "new")
        rejected = {}
        for reason, proof in (
            ("domain_unknown", None),
            ("outside_domain", canonical(rig | {"load_family": "shift"})),
        ):
            try:
                activation(bench, plant, model, selected, proof, "forbidden")
            except Refusal as exc:
                require(str(exc) == reason, "wrong_refusal")
                rejected[reason] = True
            else:
                raise AssertionError("unqualified default enabled")
        rollback = h.append(
            h.packet(
                "rollback",
                base,
                previous=selected,
                actor="installer",
                reason=b"revert exercise",
            )
        )
        restored = activation(bench, plant, model, rollback, evidence, "restored")
        require(assess_pair(restored, adopted, True) == "pass", "rollback_mismatch")
        export_git(h, [review], path / "history.git")
        report.update(
            card=card,
            base=base,
            candidate=child,
            review=review,
            promote=selected,
            rollback=rollback,
            refusals=rejected,
            restart=adopted,
            restored=restored,
        )
        bench.save()
        (path / "summary.json").write_bytes(canonical(report) + b"\n")
        return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--native", type=Path, default=default_adapter())
    args = parser.parse_args()
    result = evaluate(args.output, args.native.resolve(strict=True))
    print(json.dumps({k: result[k] for k in ("before", "after", "card", "refusals")}, indent=2))
