"""Re-create all candidate sets, ranking decisions, paired outcomes and dynamics."""

import argparse
import json
from collections import Counter
from pathlib import Path

from examples.authoring import audit, bench, plan, policy, study
from weftlark.lock import Archive, canonical, digest, parse, require

from . import loads, physics


def passed(row):
    return row is not None and plan.acceptable(row)


def summarize(pairs):
    report = dict(total=len(pairs))
    for name in loads.STRATEGIES:
        active = [r[name] for r in pairs if r[name] is not None]
        grades = audit.describe(active)
        require(grades["receipts"] == grades["commands"], "lost_receipt")
        report[name] = dict(
            success=sum(map(passed, active)),
            abstained=len(pairs) - len(active),
            unknown=sum(r["result"] == "unknown" for r in active),
            asks=sum(bool(r["asks"]) for r in active),
            missed=grades["failure_without_request"],
            missed_speed_only=grades["speed_only_without_request"],
        )
    for name in loads.STRATEGIES[:-1]:
        counts = Counter()
        for pair in pairs:
            if pair[name] is None or pair["codex"] is None:
                counts["not_paired"] += 1
            else:
                former, latter = passed(pair[name]), passed(pair["codex"])
                counts[
                    ("both" if former else "codex_only")
                    if latter
                    else ("other_only" if former else "neither")
                ] += 1
        report[name]["vs_codex"] = dict(counts)
    return report


def inspect(root, out):
    seen = set()
    pairs = {band: [] for band in loads.SHIFTS}
    groups = []
    slots = scans = 0
    plans = {}
    for sdk in loads.FIXTURES:
        directory = out / sdk
        store = Archive(directory / "objects")
        spec = loads.design(root, sdk)
        require(
            canonical(spec) == canonical(study.load(directory, "design.json")), "wrong_plan"
        )
        plans[sdk] = digest(canonical(spec))

        def review(name, rows, cases, table, *, store=store, sdk=sdk):
            for i, (r, scene) in enumerate(zip(rows, cases, strict=True)):
                require(
                    r["run"] == f"load.{sdk}.{name}.{i}"
                    and r["scene"] == scene
                    and r["sdk"] == sdk,
                    "wrong_case",
                )
                release = parse(store.read(r["release"]))
                require(
                    store.read(release["artifacts"]["memory"]) == canonical(table),
                    "wrong_table",
                )
                audit.evidence(store, r, seen)
                physics.integrate(r, parse(store.read(r["evidence"])))

        frozen = study.load(directory, "frozen.json")
        tests = study.load(directory, "tests.json")
        for j, (load, group, state, evaluations) in enumerate(
            zip(loads.LOADS, spec["groups"], frozen, tests, strict=True)
        ):
            cases = group["practice"]
            review(f"{j}.scan", state["scans"], cases, policy.BASELINE)
            scans += len(cases)
            inputs = [bench.observations(store, r) for r in state["scans"]]
            result = loads.generate(inputs, spec["tools"])
            require(canonical(result) == canonical(state["candidates"]), "changed_design")
            slots += len(cases) * result["slots"]
            require(
                set(state["practice"]) == set(state["choices"]) == set(loads.TOOLS),
                "wrong_authors",
            )
            for tool, tables in result["tables"].items():
                practice = state["practice"][tool]
                for i, (table, rows) in enumerate(zip(tables, practice, strict=True)):
                    review(f"{j}.{tool}.practice.{i}", rows, cases, table)
                require(
                    canonical(loads.choose(tables, practice))
                    == canonical(state["choices"][tool]),
                    "wrong_selection",
                )
            indices = loads.selections(state, spec["frozen"])
            require(set(evaluations) == set(indices), "missing_strategy")
            report = dict(sdk=sdk, load=load, slots=result["slots"], choices=state["choices"])
            for band, withheld in group["withheld"].items():
                combined = [dict() for _ in withheld]
                for name, table in indices.items():
                    recorded = evaluations[name]
                    if table is None:
                        require(recorded is None, "unqualified_attempt")
                        rows = [None] * len(withheld)
                    else:
                        require(set(recorded) == set(loads.SHIFTS), "wrong_test_groups")
                        rows = recorded[band]
                        review(f"{j}.{name}.{band}", rows, withheld, table)
                    for pair, row in zip(combined, rows, strict=True):
                        pair[name] = row
                pairs[band].extend(combined)
                report[band] = {
                    k: sum(passed(p[k]) for p in combined) if t is not None else None
                    for k, t in indices.items()
                }
            groups.append(report)
    tests = sum(
        r is not None for band in pairs.values() for pair in band for r in pair.values()
    )
    require(scans + 2 * slots + tests == len(seen), "episode_count")
    return dict(
        plans=plans,
        episodes=len(seen),
        scans=scans,
        practice_per_tool=slots,
        tests=tests,
        results={band: summarize(values) for band, values in pairs.items()},
        groups=groups,
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("out", type=Path)
    cli.add_argument("--compare", type=Path)
    args = cli.parse_args()
    result = inspect(args.root, args.out)
    if args.compare:
        require(
            canonical(result) == canonical(parse(args.compare.read_bytes())), "changed_result"
        )
    print(json.dumps(result, sort_keys=True, indent=2))
