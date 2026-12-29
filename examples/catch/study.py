"""Search, compare, select and roll back a local optical program in simulation."""

import argparse
import csv
import json
from dataclasses import asdict
from pathlib import Path

from weftlark.learning import History, export_git
from weftlark.lock import Archive, Refusal, canonical, parse, require

from . import plan
from .admission import assess, commissioning
from .bench import behavior, configuration, episode
from .mujoco_plant import Plant
from .policy import Program
from .search import BASE, search


def trace(row):
    return {"run": row["run"], "evidence": row["evidence"]}


def history(directory, checker):
    return History(
        Archive(directory / "objects"),
        checker,
        subject="optical.catch",
        world="simulation",
        domain=canonical(commissioning(Plant, height_mm=[240, 260], x_mm=[-2, 2])),
    )


def evaluate(directory, checker):
    directory.mkdir(parents=True, exist_ok=False)
    h = history(directory, checker)
    archive = h.archive
    base = archive.publish(configuration(), behavior(BASE))
    first = h.append(
        h.packet("seed", base, previous=None, actor="installer", reason=b"benchmark")
    )
    program, training, method = search(Plant, archive, base)
    child = archive.publish(configuration(), behavior(program), parent=base)
    trial_plan = canonical(
        dict(
            code=archive.put(Path(plan.__file__).read_bytes()),
            cases=[asdict(s) for s in plan.HOLDOUT],
            require="all predeclared outcomes and fewer routine interventions",
        )
    )
    change = h.propose(
        first,
        child,
        part="memory",
        author="provider",
        method=method,
        practice=[dict(group=archive.put(canonical(r["scene"])), **trace(r)) for r in training],
        plan=trial_plan,
        holdout=[plan.group(s) for s in plan.HOLDOUT],
    )
    before = []
    after = []
    trials = []
    for i, s in enumerate(plan.HOLDOUT):
        old = episode(Plant, archive, s, BASE, f"before.{i}", release=base)
        new = episode(Plant, archive, s, program, f"after.{i}", release=child)
        before.append(old)
        after.append(new)
        trials.append(
            dict(
                group=archive.put(canonical(asdict(s))),
                before=trace(old),
                after=trace(new),
                finding="pass" if plan.acceptable(new) else "fail",
            )
        )
    scores = dict(
        before=plan.summary(before),
        after=plan.summary(after),
        presence_only_fp=sum(r["presence_only"] and not r["truth"] for r in training),
        range_fp=sum(r["false_release"] for r in training),
        practice_held=sum(r["truth"] for r in training),
        practice_confirmed=sum(r["grade"] == "success" for r in training),
        practice=len(training),
        search=parse(method),
    )
    print(json.dumps(scores, indent=2))
    review = h.review(change, reviewer="monitor", report=canonical(scores), trials=trials)
    for s, r in zip(plan.HOLDOUT, after, strict=True):
        if not plan.acceptable(r):
            print("unexpected", s, r["requests"], r["grade"], r["truth"], r["clearance_mm"])
    if (
        scores["after"]["unexpected"]
        or scores["after"]["attention"] >= scores["before"]["attention"]
    ):
        export_git(h, [review], directory / "history.git")
        raise RuntimeError("comparison failed, base retained")
    second = h.append(
        h.packet(
            "promote",
            child,
            previous=first,
            actor="installer",
            review=review,
            reason=b"fewer calls with held-out ball and monitor criteria met",
        )
    )

    declared = commissioning(Plant, height_mm=[254, 256], x_mm=[-1, 1])

    def replay(name, expected):
        fresh = history(directory, checker)
        selected = fresh.resolve(expected, evidence=canonical(declared), assess=assess)
        memory = fresh.get(selected)["artifacts"]["memory"]
        p = Program(**fresh.get(memory))
        return episode(
            Plant, fresh.archive, plan.Scene(255, fault="pulse"), p, name, release=selected
        )

    admissions = []

    def refuse(label, bounds, reason):
        proof = canonical(bounds) if bounds is not None else None
        try:
            h.resolve(second, evidence=proof, assess=assess)
        except Refusal as exc:
            require(str(exc) == reason, "wrong_refusal")
            admissions.append(dict(test=label, evidence=bounds, refusal=reason))
        else:
            raise RuntimeError("unqualified default enabled")

    refuse("missing", None, "domain_unknown")
    refuse("boundary", declared | {"height_mm": [259, 261]}, "domain_unknown")
    refuse("another_engine", declared | {"engine": "kit"}, "outside_domain")
    for i, s in enumerate(plan.OUTSIDE):
        limits = commissioning(Plant, height_mm=[s.height_mm] * 2, x_mm=[s.x_mm] * 2)
        refuse(f"outside.{i}", limits, "outside_domain")

    # Deliberate, separately identified extrapolation trials, excluded from review.
    outside = [
        episode(Plant, archive, s, program, f"outside.{i}", release=child)
        for i, s in enumerate(plan.OUTSIDE)
    ]
    enabled = replay("selected", second)
    third = h.append(
        h.packet(
            "rollback",
            base,
            previous=second,
            actor="installer",
            reason=b"explicit recovery test",
        )
    )
    restored = replay("restored", third)
    if enabled["grade"] != "success" or restored["grade"] != "failure":
        raise RuntimeError("unexpected selection behavior")
    export_git(h, [review], directory / "history.git")
    result = dict(
        scores=scores,
        admissions=admissions,
        declared=declared,
        outside=outside,
        seed=first,
        change=change,
        review=review,
        promotion=second,
        rollback=third,
        enabled=enabled,
        restored=restored,
    )
    (directory / "summary.json").write_text(json.dumps(result, indent=2) + "\n")
    with (directory / "paired.csv").open("x", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(
            "side,height_mm,x_mm,fault,reads,trigger_ns,start_ns,dispatches,receipts,attention,reason,grade,held,false_release,clearance_mm".split(
                ","
            )
        )
        for side, rows in (("before", before), ("after", after)):
            for r in rows:
                s = r["scene"]
                writer.writerow(
                    [
                        side,
                        s["height_mm"],
                        s["x_mm"],
                        s["fault"],
                        r["reads"],
                        r["trigger_ns"],
                        r["start_ns"],
                        r["dispatches"],
                        r["receipts"],
                        r["attention"],
                        " ".join(r["requests"]),
                        r["grade"],
                        int(r["truth"]),
                        int(r["false_release"]),
                        r["clearance_mm"],
                    ]
                )
    (directory / "program.json").write_bytes(canonical(asdict(program)) + b"\n")
    print(
        "selected",
        enabled["grade"],
        "restored",
        restored["grade"],
        "git",
        str(directory / "history.git"),
    )


def main():
    args = argparse.ArgumentParser()
    args.add_argument("out", type=Path)
    args.add_argument("--checker", type=Path, default=Path("target/release/weftlark-learn"))
    ns = args.parse_args()
    evaluate(ns.out, ns.checker)


if __name__ == "__main__":
    main()
