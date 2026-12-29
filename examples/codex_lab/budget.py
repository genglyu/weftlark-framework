"""Secondary analysis of the fixed load grid. Spend up to 12 slots per author.

No new design calls. Reuse a measured trajectory only for the very same table,
fixture and goal. The 12 policies share data and do not add independent cases.
"""

import argparse
import json
from collections import defaultdict
from pathlib import Path

from examples.authoring import audit, bench, plan, policy, study
from weftlark.lock import Archive, canonical, digest, parse, require

from . import audit_loads, loads, package, physics

CAPS = range(1, plan.BUDGET + 1)


class Extra:
    """Generate missing trials or check the same keyed evidence without a simulator."""

    def __init__(self, directory, sdk, source):
        self.sdk, self.create = sdk, source is not None
        self.folder = directory / "budget"
        if self.create:
            self.folder.mkdir(exist_ok=False)
            bench.setup(source, sdk)
        self.store = Archive(self.folder / "objects")
        self.seen = set()
        self.raw = {} if self.create else study.load(self.folder, "extra.json")

    def play(self, name, table, cases):
        expected = canonical(policy.validate(table))
        release = (
            self.store.publish(bench.config(), bench.behavior(expected))
            if self.create
            else None
        )
        rows = []
        for i, scene in enumerate(cases):
            key = f"budget.{self.sdk}.{name}.{i}"
            if self.create:
                row = bench.run_trial(self.store, self.sdk, scene, key, release)
                self.raw[key] = row
            else:
                row = self.raw[key]
                metadata = parse(self.store.read(row["release"]))
                require(
                    self.store.read(metadata["artifacts"]["memory"]) == expected, "wrong_table"
                )
            require(
                row["run"] == key and row["scene"] == scene and row["sdk"] == self.sdk,
                "wrong_case",
            )
            audit.evidence(self.store, row, self.seen)
            physics.integrate(row, parse(self.store.read(row["evidence"])))
            rows.append(row)
        return rows

    def freeze(self, name, value):
        if self.create:
            study.save(self.folder, name, value)
        else:
            require(
                canonical(study.load(self.folder, name)) == canonical(value), "changed_budget"
            )


def study_one(out, sdk, source=None):
    directory = out / sdk
    spec = study.load(directory, "design.json")
    store = Archive(directory / "objects")
    original = study.load(directory, "frozen.json")
    require(
        digest(canonical(spec)) == study.load(package.FIXTURE, "loads.json")["plans"][sdk],
        "changed_experiment",
    )
    extra = Extra(directory, sdk, source)
    extra.freeze(
        "rules.json",
        dict(
            caps=list(CAPS),
            experiment=digest(canonical(spec)),
            order="proposal",
            procedure=digest(Path(__file__).read_bytes()),
        ),
    )
    training = []
    for j, (group, state) in enumerate(zip(spec["groups"], original, strict=True)):
        logs = [bench.observations(store, r) for r in state["scans"]]
        raw = package.generate(package.reviewed()["source"].encode(), logs, package.REVIEWED)
        tables = policy.candidates(raw, budget=plan.BUDGET)
        old = state["candidates"]
        require(
            digest(canonical(tables)) == old["proposals"]["codex"]
            and old["tables"]["codex"] == tables[: old["slots"]]
            and old["proposed"]["reference"] == old["slots"],
            "other_candidates",
        )
        authors = old["tables"] | dict(codex=tables)
        choices = {}
        for tool, options in authors.items():
            practice = list(state["practice"][tool])
            for i in range(len(practice), len(options)):
                practice.append(
                    extra.play(f"practice.{j}.{tool}.{i}", options[i], group["practice"])
                )
            choices[tool] = [
                loads.choose(options[:cap], practice[:cap])["index"] for cap in CAPS
            ]
        training.append(dict(tables=authors, choices=choices))
    practice_count = len(extra.seen)
    extra.freeze("choices.json", training)

    # Open the earlier holdouts only after all prefix choices have been fixed.
    tests = study.load(directory, "tests.json")
    stats = defaultdict(lambda: dict(practice=0, near=[], far=[]))
    for j, (state, trained, measured) in enumerate(zip(original, training, tests, strict=True)):
        scenes = spec["groups"][j]["withheld"]
        for tool in loads.TOOLS:
            options = trained["tables"][tool]
            earlier = state["choices"][tool]["index"]
            cache = {earlier: measured[tool]} if earlier is not None else {}
            if tool == "codex":
                cache.setdefault(0, measured["first"])
            for cap, choice in zip(CAPS, trained["choices"][tool], strict=True):
                info = stats[cap, tool]
                info["practice"] += min(cap, len(options)) * len(spec["groups"][j]["practice"])
                if choice is not None and choice not in cache:
                    cache[choice] = {
                        band: extra.play(
                            f"test.{j}.{tool}.{choice}.{band}", options[choice], cases
                        )
                        for band, cases in scenes.items()
                    }
                for band, cases in scenes.items():
                    rows = cache[choice][band] if choice is not None else [None] * len(cases)
                    info[band].extend(rows)
    require(extra.seen == set(extra.raw), "unexpected_trial")
    if extra.create:
        extra.freeze("extra.json", extra.raw)
    return stats, practice_count, len(extra.seen)


def summarize(out):
    per = [study_one(out, sdk) for sdk in loads.FIXTURES]
    curve = []
    for cap in CAPS:
        row = dict(cap=cap)
        for tool in loads.TOOLS:
            stats = [s[cap, tool] for s, _, _ in per]
            values = dict(practice=sum(s["practice"] for s in stats))
            for band in loads.SHIFTS:
                rows = [r for s in stats for r in s[band]]
                ran = [r for r in rows if r is not None]
                values[band] = dict(
                    total=len(rows),
                    success=sum(map(audit_loads.passed, rows)),
                    abstained=len(rows) - len(ran),
                    asks=sum(bool(r["asks"]) for r in ran),
                    missed=sum(not r["asks"] and r["result"] == "failure" for r in ran),
                    unknown=sum(r["result"] == "unknown" for r in ran),
                )
            row[tool] = values
        curve.append(row)
    return dict(
        extra_episodes=sum(n for _, _, n in per),
        extra_practice=sum(p for _, p, _ in per),
        curve=curve,
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("out", type=Path)
    cli.add_argument("--run", choices=loads.FIXTURES)
    cli.add_argument("--source", type=Path)
    cli.add_argument("--compare", type=Path)
    args = cli.parse_args()
    if args.run:
        require(args.source is not None, "missing_source")
        _, practice, total = study_one(args.out, args.run, args.source)
        print(args.run, practice, "extra practice trials,", total, "total extra trials")
    else:
        original = audit_loads.inspect(args.root, args.out)
        require(
            canonical(original) == canonical(study.load(package.FIXTURE, "loads.json")),
            "changed_grid",
        )
        result = summarize(args.out)
        if args.compare:
            require(
                canonical(result) == canonical(parse(args.compare.read_bytes())),
                "changed_result",
            )
        print(json.dumps(result, sort_keys=True, indent=2))
