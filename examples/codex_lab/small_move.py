"""Match a memory from an ordinary short move using earlier step responses.

Follow-up on the same version contexts. All downstream outcomes are paired
replays from versions.py. Only the small move needs a new simulator episode.
"""

import argparse
import json
from collections import Counter
from pathlib import Path

from examples.authoring import audit, plan, study
from weftlark.lock import Archive, canonical, digest, parse, require

from . import budget, loads, relearn, versions, watch

GOAL = (2000, -2000)
SAMPLES = 6


def response(store, row):
    audit.evidence(store, row, set())
    q, u, _ = watch.reference(store, row)
    require(
        len(q) > SAMPLES and q[0] == [0, 0] and all(u[0]) and u[:SAMPLES] == [u[0]] * SAMPLES,
        "no_step_response",
    )
    return dict(u=u[0], q=q[1 : SAMPLES + 1])


def consistent(model, observed, commands):
    """Convolve signed changes with the measured response to a single step.

    Quantization uncertainty is 5 µm for each stored response and for the
    observation. All 6 samples are required. No floating-point thresholds.
    """
    require(len(observed) == len(commands) == SAMPLES, "incomplete_motion")
    for j in (0, 1):
        u = model["u"][j]
        changes = [x[j] - p[j] for x, p in zip(commands, [[0, 0]] + commands[:-1], strict=True)]
        for k, point in enumerate(observed):
            projected = sum(changes[i] * model["q"][k - i][j] for i in range(k + 1))
            bound = 5 * (abs(u) + sum(map(abs, changes[: k + 1])))
            if abs(point[j] * u - projected) > bound:
                return False
    return True


def series(earlier, repaired, previous, out, sdk, source=None):
    folder = out / sdk
    if source is not None:
        folder.mkdir(exist_ok=False)
    ledger = budget.Extra(folder, sdk, source)
    spec = versions.design(earlier, repaired, sdk)
    old = previous / sdk / "budget"
    require(canonical(spec) == canonical(study.load(old, "versions.json")), "wrong_versions")
    ledger.freeze(
        "design.json",
        dict(
            goal=GOAL,
            samples=SAMPLES,
            versions=digest(canonical(spec)),
            source=digest(Path(__file__).read_bytes()),
        ),
    )

    def step_data(root):
        path = root / sdk / "budget"
        return Archive(path / "objects"), study.load(path, "extra.json")

    base, old_scans = step_data(earlier)
    update, new_scans = step_data(repaired)
    choices = []
    for entry in spec["selected"]:
        i = entry["group"]
        j = i // len(relearn.SHIFTS)
        models = dict(
            previous=response(base, old_scans[f"budget.{sdk}.study.{j}.scan.0"]),
            recent=response(update, new_scans[f"budget.{sdk}.block.{i}.scan.0"]),
        )
        for world in versions.WORLDS:
            test = plan.scene(entry["worlds"][world], *GOAL)
            label = f"version.{i}.{world}"
            (row,) = ledger.play(label + ".small", entry["tables"]["previous"], [test])
            q, u, _ = watch.reference(ledger.store, row)
            matches = [
                key
                for key, s in models.items()
                if consistent(s, q[1 : SAMPLES + 1], u[:SAMPLES])
            ]
            choices.append(
                dict(label=label, world=world, matches=matches, completed=plan.acceptable(row))
            )
    require(set(ledger.raw) == ledger.seen, "unexpected_episode")
    if source is not None:
        ledger.freeze("extra.json", ledger.raw)
    ledger.freeze("choices.json", choices)
    # Re-open the previously scored targets only after the choices are fixed.
    tests = study.load(old, "extra.json")
    store = Archive(old / "objects")
    groups = {w: Counter() for w in versions.WORLDS}
    seen = set()
    for record in choices:
        stats = groups[record["world"]]
        stats["checks"] += 1
        stats["settled"] += record["completed"]
        prefix = f"budget.{sdk}." + record["label"]
        step = tests[prefix + ".check.0"]
        audit.evidence(store, step, seen)
        stats["step_settled"] += plan.acceptable(step)
        stats["unique"] += len(record["matches"]) == 1
        if not record["completed"] or len(record["matches"]) != 1:
            stats["abstained"] += len(versions.TESTS)
            continue
        key = record["matches"][0]
        stats[key] += 1
        for trial in range(len(versions.TESTS)):
            row = tests[f"{prefix}.{key}.{trial}"]
            audit.evidence(store, row, seen)
            stats["tasks"] += 1
            stats["success"] += plan.acceptable(row)
    return groups


def summarize(earlier, repaired, previous, out):
    values = [series(earlier, repaired, previous, out, s) for s in loads.FIXTURES]
    fields = (
        "checks",
        "settled",
        "step_settled",
        "unique",
        "previous",
        "recent",
        "tasks",
        "success",
        "abstained",
    )
    worlds = {w: {k: sum(d[w][k] for d in values) for k in fields} for w in versions.WORLDS}
    return dict(
        episodes=sum(r["checks"] for r in worlds.values()),
        designs={
            sdk: digest(canonical(study.load(out / sdk / "budget", "design.json")))
            for sdk in loads.FIXTURES
        },
        worlds=worlds,
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for key in ("earlier", "repaired", "previous", "out"):
        cli.add_argument(key, type=Path)
    cli.add_argument("--run", choices=loads.FIXTURES)
    cli.add_argument("--source", type=Path)
    cli.add_argument("--compare", type=Path)
    a = cli.parse_args()
    folders = (a.earlier, a.repaired, a.previous, a.out)
    if a.run:
        require(a.source is not None, "missing_source")
        print(a.run, series(*folders, a.run, a.source))
    else:
        values = summarize(*folders)
        if a.compare:
            require(
                canonical(values) == canonical(parse(a.compare.read_bytes())), "changed_checks"
            )
        print(json.dumps(values, sort_keys=True, indent=2))
