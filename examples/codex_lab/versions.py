"""Preserve both memories after a repair. Evaluate only in an isolated lab."""

import argparse
import json
from pathlib import Path

from examples.authoring import audit, plan, policy, study
from weftlark.lock import Archive, canonical, digest, parse, require

from . import budget, loads, physics, relearn, stopping, watch

CHECK = (11300, 12200)
TESTS = ((13500, -14500), (-7400, 12100), (-11900, -13500))
WORLDS = ("same", "returned", "opposite")
SOURCES = ("previous", "recent")
MATCHERS = ("first", "both")


def signature(readings, commands):
    """No labels, fixture parameters, instantaneous velocities or grades."""
    require(
        len(readings) == 3
        and len(commands) == 2
        and commands[0] == commands[1]
        and readings[0] == [0, 0]
        and all(len(q) == 2 for q in [*readings, *commands])
        and all(type(x) is int and x % 10 == 0 for q in [*readings, *commands] for x in q)
        and all(commands[0]),
        "invalid_check",
    )
    return dict(u=commands[0], q=readings[1:])


def matches(a, b, samples):
    # Unity-gain linear response to a held input from rest. A reading is
    # rounded to 10 µm. Compare normalized intervals without division.
    for axis in (0, 1):
        ua, ub = a["u"][axis], b["u"][axis]
        for t in range(samples):
            d = a["q"][t][axis] * ub - b["q"][t][axis] * ua
            if abs(d) > 5 * (abs(ua) + abs(ub)):
                return False
    return True


def select(models, observed, samples):
    possible = [k for k, v in models.items() if matches(v, observed, samples)]
    return possible[0] if len(possible) == 1 else None


def measure(store, row):
    readings, commands, _ = watch.reference(store, row)
    return signature(readings[:3], commands[:2])


def design(earlier, repaired, sdk):
    root = repaired / sdk / "budget"
    fit = study.load(root, "refits.json")
    triggers = study.load(root, "triggers.json")
    spec = relearn.design(earlier, sdk)
    require(canonical(study.load(root, "relearn.json")) == canonical(spec), "wrong_repair_plan")
    baseline = stopping.design(sdk)
    scans = []
    for archive in (earlier, repaired):
        folder = archive / sdk / "budget"
        scans.append((Archive(folder / "objects"), study.load(folder, "extra.json")))
    seen = set()

    def reference(index, key, case):
        store, rows = scans[index]
        row = rows[f"budget.{sdk}.{key}.scan.0"]
        require(row["sdk"] == sdk and row["scene"] == case, "wrong_reference")
        if row["run"] not in seen:
            audit.evidence(store, row, seen)
            physics.integrate(row, parse(store.read(row["evidence"])))
        return measure(store, row)

    selected = []
    for i, (setup, active, decision) in enumerate(
        zip(spec["blocks"], triggers, fit, strict=True)
    ):
        if not active["projection"]:
            continue
        j = i // len(relearn.SHIFTS)
        center = stopping.LOADS[j]
        mass = setup["mass"]
        require(center != mass and decision["table"] is not None, "unavailable_memory")
        previous = reference(0, f"study.{j}", baseline["groups"][j]["practice"][0])
        recent = reference(1, f"block.{i}", plan.scene(mass, *relearn.SCANS[0]))
        selected.append(
            dict(
                group=i,
                tables=dict(previous=setup["initial"], recent=decision["table"]),
                models=dict(previous=previous, recent=recent),
                worlds=dict(same=mass, returned=center, opposite=2 * center - mass),
            )
        )
    require(not set((CHECK, *TESTS)).intersection(spec["goals"]), "shared_goal")
    return dict(
        sdk=sdk,
        selected=selected,
        check=CHECK,
        tests=TESTS,
        source=digest(Path(__file__).read_bytes()),
        history=digest(canonical([triggers, fit])),
    )


def series(earlier, repaired, out, sdk, source=None):
    folder = out / sdk
    if source is not None:
        folder.mkdir(exist_ok=False)
    ledger = budget.Extra(folder, sdk, source)
    spec = design(earlier, repaired, sdk)
    ledger.freeze("versions.json", spec)
    choices = []
    for group in spec["selected"]:
        for world in WORLDS:
            mass = group["worlds"][world]
            label = f"version.{group['group']}.{world}"
            (row,) = ledger.play(label + ".check", policy.BASELINE, [plan.scene(mass, *CHECK)])
            view = measure(ledger.store, row)
            choice = {
                key: select(group["models"], view, n) for n, key in enumerate(MATCHERS, 1)
            }
            choices.append(dict(label=label, choice=choice))
    ledger.freeze("choices.json", choices)
    for index, group in enumerate(spec["selected"]):
        for k, world in enumerate(WORLDS):
            request = choices[index * len(WORLDS) + k]
            cases = [plan.scene(group["worlds"][world], *goal) for goal in TESTS]
            results = {
                key: ledger.play(request["label"] + "." + key, group["tables"][key], cases)
                for key in SOURCES
            }
            yield world, request["choice"], results
    require(set(ledger.raw) == ledger.seen, "unexpected_run")
    if source is not None:
        ledger.freeze("extra.json", ledger.raw)


def summarize(earlier, repaired, out):
    groups = {w: [] for w in WORLDS}
    for sdk in loads.FIXTURES:
        for world, choice, results in series(earlier, repaired, out, sdk):
            groups[world].append((choice, results))
    report = {}
    for world, items in groups.items():
        summary = dict(blocks=len(items), tasks=len(items) * len(TESTS))
        for name in (*SOURCES, *MATCHERS):
            choices = [name if name in SOURCES else c[name] for c, _ in items]
            rows = [
                row
                for key, (_, r) in zip(choices, items, strict=True)
                if key is not None
                for row in r[key]
            ]
            summary[name] = dict(
                previous=choices.count("previous"),
                recent=choices.count("recent"),
                abstained=choices.count(None) * len(TESTS),
                success=sum(map(plan.acceptable, rows)),
                failure=sum(r["result"] == "failure" for r in rows),
                unknown=sum(r["result"] == "unknown" for r in rows),
            )
        report[world] = summary
    return dict(
        designs={s: digest(canonical(design(earlier, repaired, s))) for s in loads.FIXTURES},
        worlds=report,
        episodes=sum(len(v) for v in groups.values()) * (1 + len(TESTS) * len(SOURCES)),
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("earlier", type=Path)
    cli.add_argument("repaired", type=Path)
    cli.add_argument("out", type=Path)
    cli.add_argument("--run", choices=loads.FIXTURES)
    cli.add_argument("--source", type=Path)
    cli.add_argument("--compare", type=Path)
    a = cli.parse_args()
    if a.run:
        require(a.source is not None, "missing_source")
        print(
            a.run,
            sum(1 for _ in series(a.earlier, a.repaired, a.out, a.run, a.source)),
            "version choices",
        )
    else:
        result = summarize(a.earlier, a.repaired, a.out)
        if a.compare:
            require(
                canonical(result) == canonical(parse(a.compare.read_bytes())), "changed_result"
            )
        print(json.dumps(result, sort_keys=True, indent=2))
