"""Can a late warning improve the *next* task without another Codex call?

The slides start each episode from rest. The fixture keeps an
undisclosed mass constant within a block. Only the referee can read that mass.
All decisions preceding the new goals are frozen and checked on re-entry.
"""

import argparse
from pathlib import Path

from examples.authoring import bench, plan, policy
from weftlark.lock import digest, require

from . import budget, loads, package, retune, stopping, watch

# Separate trials for the triggering action, identification, practice, one
# qualification run and three future tasks. No shared training or test goals.
SHIFTS = (0, -9, 9, -20, 20, -30, 30)
START = (14400, -14100)
SCANS = ((11500, -9700), (-8600, 11300), (12300, 10800))
PRACTICE = ((12600, -14100), (9300, 7800), (-14500, 11000))
QUALIFY = (-13200, -14100)
FUTURE = ((9800, 12700), (-14100, 7600), (14700, -13600))
METHODS = ("frozen", "original", "motion", "projection", "referee", "always")


def design(earlier, sdk):
    old = watch.decisions(earlier, sdk)
    goals = [START, *SCANS, *PRACTICE, QUALIFY, *FUTURE]
    require(
        len(set(goals)) == len(goals)
        and not set(goals).intersection((*loads.GOALS, *stopping.GOALS, *watch.GOALS)),
        "repeated_goal",
    )
    blocks = []
    for j, center in enumerate(stopping.LOADS):
        state = old[j]
        initial = state["tables"]["codex"][state["choices"]["reserve"]["choice"]]
        for shift in SHIFTS:
            mass = center * (100 + shift) // 100
            blocks.append(dict(mass=mass, shift=shift, initial=initial))
    require(len({s["mass"] for s in blocks}) == len(blocks), "repeated_mass")
    return dict(
        sdk=sdk,
        earlier=watch.CHOICES[sdk],
        blocks=blocks,
        goals=goals,
        methods=METHODS,
        source=package.REVIEWED,
        rules={
            Path(p).name: digest(Path(p).read_bytes())
            for p in (
                __file__,
                watch.__file__,
                retune.__file__,
                policy.__file__,
                bench.__file__,
            )
        },
    )


def triggers(readings, goal):
    """Model-free decisions. Only host-visible positions up to the actual stop."""
    return {
        name: watch.expected(readings, goal, level)[1] is not None
        for name, level in (("original", 0), ("motion", 2), ("projection", 3))
    }


def refit(logs, practice, qualify):
    """No block labels. Numerical generation and practice see no future tests."""
    inputs = [row | dict(run=f"step{i}") for i, row in enumerate(logs)]
    raw = package.generate(package.reviewed()["source"].encode(), inputs, package.REVIEWED)
    candidates = policy.candidates(raw, budget=plan.BUDGET)
    best = None
    tried = 0
    for i, table in enumerate(candidates):
        rows = practice(i, table)
        tried += len(rows)
        score = retune.score(rows, i, table)
        if score is not None and (best is None or score < best):
            best = score
            if score[0] <= 0.25:
                break
    index = None if best is None else best[-1]
    table = None if index is None else candidates[index]
    checked = table is not None
    if checked and not plan.acceptable(qualify(table)):
        table = None
    return dict(proposal=digest(raw), index=index, practice=tried, checked=checked, table=table)


def study_one(earlier, out, sdk, source=None):
    folder = out / sdk
    run = source is not None
    if run:
        folder.mkdir(exist_ok=False)
    ledger = budget.Extra(folder, sdk, source)
    spec = design(earlier, sdk)
    ledger.freeze("relearn.json", spec)

    def play(i, name, table, goals):
        mass = spec["blocks"][i]["mass"]
        tests = [plan.scene(mass, *g) for g in goals]
        return ledger.play(f"block.{i}.{name}", table, tests)

    decisions = []
    for i, block in enumerate(spec["blocks"]):
        (row,) = play(i, "trigger", block["initial"], [START])
        readings = watch.reference(ledger.store, row)[0]
        active = triggers(readings, START)
        require(active["original"] == bool(row["asks"]), "missed_ask")
        # The privileged comparison is never offered to the local policy.
        active.update(frozen=False, always=True, referee=row["result"] == "failure")
        decisions.append(active)
    ledger.freeze("triggers.json", decisions)

    # The always-relearn control requires the same scans even for blocks
    # that another policy skips. Count shared outcomes at most once.
    def train(i):
        scans = play(i, "scan", policy.BASELINE, SCANS)
        return refit(
            [bench.observations(ledger.store, r) for r in scans],
            lambda k, t: play(i, f"practice.{k}", t, PRACTICE),
            lambda t: play(i, "qualify", t, [QUALIFY])[0],
        )

    plans = [train(i) for i in range(len(decisions))]
    ledger.freeze("refits.json", plans)
    past = len(ledger.seen)
    results = []
    for i, (block, active, model) in enumerate(
        zip(spec["blocks"], decisions, plans, strict=True)
    ):
        old = play(i, "old", block["initial"], FUTURE)
        new = play(i, "new", model["table"], FUTURE) if model["table"] is not None else []
        results.append((block["shift"], active, model, old, new))
    require(set(ledger.raw) == ledger.seen, "unexpected_episode")
    if run:
        ledger.freeze("extra.json", ledger.raw)
    return results, past, len(ledger.seen)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("earlier", type=Path)
    cli.add_argument("out", type=Path)
    cli.add_argument("--source", type=Path, required=True)
    cli.add_argument("--run", choices=loads.FIXTURES, required=True)
    args = cli.parse_args()
    groups, past, total = study_one(args.earlier, args.out, args.run, args.source)
    print(args.run, len(groups), "blocks", past, "before holdout", total, "episodes")
