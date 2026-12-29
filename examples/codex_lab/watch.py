"""Fresh, paired tests of a local interruption rule with frozen Codex-derived tables."""

import argparse
from pathlib import Path

from examples.authoring import judge, plan, policy, study
from weftlark.lock import canonical, digest, parse, require

from . import budget, loads, sim_pipe, stopping

# Freeze all table choices from the earlier practice before reopening the plant.
CHOICES = {
    "SharpaWave": "7e330c839f5968460c0d8a9c969e970d36fc89c8fd77d144e12a034120d39bf7",
    "ShadowHand": "cc36457e17f5237561fc44c94d3059ddfdf428b2fcce28ef487ceda232368e94",
}
POLICIES = ("reserve", "full")
OFFSETS = (3, 13, 19, 26)
GOALS = ((14100, 6900), (-10700, 13400), (6700, -13800), (-13900, -12700))


def decisions(earlier, sdk):
    folder = earlier / sdk / "budget"
    states = study.load(folder, "decisions.json")
    require(digest(canonical(states)) == CHOICES[sdk], "changed_selections")
    return states


def design(earlier, sdk):
    states = decisions(earlier, sdk)
    prior = stopping.design(sdk)
    used = {tuple(c["goal"]) for g in prior["groups"] for b in g["tests"].values() for c in b}
    used.update(tuple(c["goal"]) for g in prior["groups"] for c in g["practice"])
    require(not (used | set(loads.GOALS)).intersection(GOALS), "shared_goal")
    directory = Path(__file__).parent
    sources = [
        Path(__file__),
        Path(sim_pipe.__file__),
        directory / "memory.rs",
        directory / "replay.rs",
        directory.parents[1] / "crates/wire/examples/slide_memory.rs",
    ]
    groups = []
    for center, state in zip(stopping.LOADS, states, strict=True):
        choices = {
            name: state["tables"]["codex"][state["choices"][name]["choice"]]
            for name in POLICIES
        }
        tests = {
            str(delta): [
                plan.scene(center * (100 + sign * delta) // 100, *goal)
                for sign in (-1, 1)
                for goal in GOALS
            ]
            for delta in OFFSETS
        }
        groups.append(dict(center=center, choices=choices, tests=tests))
    cases = [canonical(c) for g in groups for b in g["tests"].values() for c in b]
    require(len(cases) == len(set(cases)), "repeated_condition")
    return dict(
        sdk=sdk,
        selections=CHOICES[sdk],
        groups=groups,
        rules={p.name: digest(p.read_bytes()) for p in sources},
    )


def expected(readings, goal, level):
    """Independent calculation. Each check needs at most two consecutive samples."""
    for i in range(17, len(readings)):
        error = [x - y for x, y in zip(readings[i], goal, strict=True)]
        change = [x - y for x, y in zip(readings[i], readings[i - 1], strict=True)]
        if max(map(abs, error)) > policy.TOLERANCE:
            return i, "unsettled"
        if level >= 1 and max(map(abs, error)) > policy.TOLERANCE - 5:
            return i, "position_margin"
        if level >= 2 and max(map(abs, change)) > judge.SPEED * policy.TICK // 10**9 - 10:
            return i, "motion_margin"
        if level >= 3 and i == policy.STEPS - 1:
            if any(
                abs(x + v) > policy.TOLERANCE - 15 for x, v in zip(error, change, strict=True)
            ):
                return i, "last_projection"
    return policy.STEPS, None


def reference(store, row):
    data = parse(store.read(row["evidence"]))
    readings = [e["values"] for e in data["log"] if e["op"] == "observe"]
    commands = [e["values"] for e in data["log"] if e["op"] == "commit"]
    expected_base = expected(readings, row["scene"]["goal"], 0)
    require(
        row["result"] in ("failure", "success")
        and expected_base == (row["commands"], row["asks"][0] if row["asks"] else None),
        "unexpected_reference",
    )
    return readings, commands, data["truth"]


def check_pair(store, row, controlled):
    readings, commands, truth = reference(store, row)
    goal = row["scene"]["goal"]
    n, reason = expected(readings, goal, 3)
    require(
        n <= len(commands)
        and canonical(controlled)
        == canonical(
            dict(
                readings=readings[: n + int(reason is not None)],
                writes=commands[:n],
                request=reason,
                truth=truth[:n],
                grade=judge.grade(truth[:n], goal),
            )
        ),
        "different_prefix",
    )


def series(earlier, out, sdk, source=None, binary=None):
    folder = out / sdk
    run = source is not None
    if run:
        folder.mkdir(exist_ok=False)
    ledger = budget.Extra(folder, sdk, source)
    spec = design(earlier, sdk)
    ledger.freeze("watch.json", spec)
    if run:
        study.save(folder, "runtime.json", dict(binary=ledger.store.put(binary.read_bytes())))
    else:
        ledger.store.read(study.load(folder, "runtime.json")["binary"])
    live = {} if run else study.load(folder, "controlled.json")
    seen = set()
    for j, group in enumerate(spec["groups"]):
        for name, table in group["choices"].items():
            for band, tests in group["tests"].items():
                rows = ledger.play(f"pair.{j}.{name}.{band}", table, tests)
                for row in rows:
                    key = row["run"]
                    if run:
                        result = sim_pipe.trial(binary, sdk, row["scene"], table)
                        live[key] = ledger.store.put(canonical(result))
                    controlled = parse(ledger.store.read(live[key]))
                    check_pair(ledger.store, row, controlled)
                    seen.add(key)
                    yield name, band, ledger.store, row, controlled
    require(set(ledger.raw) == ledger.seen == seen == set(live), "unexpected_pair")
    if run:
        ledger.freeze("extra.json", ledger.raw)
        study.save(folder, "controlled.json", live)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("earlier", type=Path)
    cli.add_argument("out", type=Path)
    cli.add_argument("--run", choices=loads.FIXTURES, required=True)
    cli.add_argument("--source", type=Path, required=True)
    cli.add_argument("--binary", type=Path, required=True)
    args = cli.parse_args()
    pairs = series(args.earlier, args.out, args.run, args.source, args.binary)
    print(args.run, sum(1 for _ in pairs), "pairs")
