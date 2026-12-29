"""Use the same reviewed tool on a new load range without another model call."""

import argparse
from pathlib import Path

from examples.authoring import audit, bench, judge, plan, policy, reopen, study, transfer
from weftlark.lock import Archive, canonical, parse, require

from . import package


def score(rows, index, table):
    if not all(map(plan.acceptable, rows)):
        return None
    worst = max(
        max(r["grade"]["error_um"] / policy.TOLERANCE, r["grade"]["speed_um_s"] / judge.SPEED)
        for r in rows
    )
    variation = sum(
        abs(a - b)
        for prev, nxt in zip([[0, 0]] + table[:-1], table, strict=True)
        for a, b in zip(prev, nxt, strict=True)
    )
    return worst, variation, index


def run(source, root):
    sdk = "SharpaWave"
    _, _, old = transfer.selected(root / f"{sdk}-lab")
    lab = root / "retune"
    lab.mkdir(exist_ok=False)
    vault = Archive(lab / "objects")
    bench.setup(source, sdk)

    def play(name, conditions, table):
        release = vault.publish(
            bench.config(), bench.behavior(canonical(policy.validate(table)))
        )
        return [
            bench.run_trial(vault, sdk, s, f"retune.{name}.{i}", release)
            for i, s in enumerate(conditions)
        ]

    study.save(
        lab, "plan.json", dict(probes=reopen.PROBES, tests=reopen.TESTS, tool=package.REVIEWED)
    )
    scans = play("observe", reopen.PROBES, policy.BASELINE)
    logs = [bench.observations(vault, r) for r in scans]
    payload = package.generate(package.reviewed()["source"].encode(), logs, package.REVIEWED)
    tables = policy.candidates(payload, budget=plan.BUDGET)
    practice = [play(f"practice.{i}", reopen.PROBES, t) for i, t in enumerate(tables)]
    choices = [
        value
        for i, rows in enumerate(practice)
        if (value := score(rows, i, tables[i])) is not None
    ]
    chosen = min(choices)[-1] if choices else None
    # Freeze the local decision before any holdout simulation starts.
    study.save(
        lab,
        "practice.json",
        dict(
            scans=scans,
            tables=vault.put(payload),
            practice=practice,
            chosen=chosen,
            eligible=len(choices),
        ),
    )
    tests = dict(frozen=play("frozen", reopen.TESTS, old))
    if chosen is not None:
        tests["refit"] = play("refit", reopen.TESTS, tables[chosen])
    study.save(lab, "test.json", tests)


def verify(root):
    lab = root / "retune"
    vault = Archive(lab / "objects")
    require(
        study.load(lab, "plan.json")
        == dict(probes=reopen.PROBES, tests=reopen.TESTS, tool=package.REVIEWED),
        "plan_changed",
    )
    record = study.load(lab, "practice.json")
    _, _, old = transfer.selected(root / "SharpaWave-lab")
    seen = set()

    def check(rows, conditions, table):
        for r, condition in zip(rows, conditions, strict=True):
            require(r["scene"] == condition and r["sdk"] == "SharpaWave", "wrong_scenario")
            release = parse(vault.read(r["release"]))
            require(
                vault.read(release["artifacts"]["memory"]) == canonical(table), "wrong_memory"
            )
            audit.evidence(vault, r, seen)

    check(record["scans"], reopen.PROBES, policy.BASELINE)
    logs = [bench.observations(vault, r) for r in record["scans"]]
    raw = package.generate(package.reviewed()["source"].encode(), logs, package.REVIEWED)
    require(raw == vault.read(record["tables"]), "inconsistent_generation")
    tables = policy.candidates(raw, budget=plan.BUDGET)
    eligible = []
    for i, (table, rows) in enumerate(zip(tables, record["practice"], strict=True)):
        check(rows, reopen.PROBES, table)
        value = score(rows, i, table)
        if value is not None:
            eligible.append(value)
    chosen = min(eligible)[-1] if eligible else None
    require(record["chosen"] == chosen and record["eligible"] == len(eligible), "wrong_choice")
    tests = study.load(lab, "test.json")
    require(
        set(tests) == ({"frozen", "refit"} if eligible else {"frozen"}), "missing_comparison"
    )
    summaries = {}
    for name, rows in tests.items():
        check(rows, reopen.TESTS, old if name == "frozen" else tables[chosen])
        summaries[name] = dict(
            nominal=audit.describe([r for r in rows if r["scene"]["fault"] == "none"]),
            faults=audit.describe([r for r in rows if r["scene"]["fault"] != "none"]),
        )
    return dict(
        episodes=len(seen), choices=len(eligible), selected=chosen, comparisons=summaries
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("root", type=Path)
    args = cli.parse_args()
    run(args.source, args.root)
    print(verify(args.root))
