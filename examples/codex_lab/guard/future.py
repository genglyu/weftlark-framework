"""Paired tests and independent refits on the original Rust-gated Dex bench."""

import argparse
from pathlib import Path

from examples.authoring import bench, plan, policy
from weftlark.lock import digest, require

from .. import budget, package, relearn
from . import design, first


def run(root, sdk, source=None):
    # Recheck the *whole* first set, including the other bench, before practice.
    signatures = first.signature(root)
    tables = design.memories()[sdk]
    blocks = [
        c for c in first.conditions(sdk) if c.family == "load" and c.goal == design.FIRST[0]
    ]
    require(len({c.block for c in blocks}) == len(blocks), "duplicate_block")
    ledger = budget.Extra(root / sdk, sdk, source)
    ledger.freeze(
        "study.json",
        dict(
            decisions=signatures,
            blocks=[c.block for c in blocks],
            loads=[c.load for c in blocks],
            goals=design.LATER,
            tool=package.REVIEWED,
            sources={
                p.name: digest(p.read_bytes())
                for p in (Path(__file__), Path(relearn.__file__), Path(bench.__file__))
            },
        ),
    )

    def play(i, part, table, goals):
        scenes = [plan.scene(blocks[i].load, *target) for target in goals]
        return ledger.play(f"judge.{i}.{part}", table, scenes)

    def train(i):
        logs = play(i, "scan", policy.BASELINE, relearn.SCANS)
        return relearn.refit(
            [bench.observations(ledger.store, r) for r in logs],
            lambda k, t: play(i, f"practice.{k}", t, relearn.PRACTICE),
            lambda t: play(i, "qualify", t, [relearn.QUALIFY])[0],
        )

    # Always-practice and never-practice are the two arms; the other policies
    # choose between these identical physical outcomes on each paired path.
    models = [train(i) for i in range(len(blocks))]
    ledger.freeze("qualification.json", models)
    records = {}
    for i, (case, model) in enumerate(zip(blocks, models, strict=True)):
        old = play(i, "retained", tables[case.group], design.LATER)
        new = play(i, "relearned", model["table"], design.LATER) if model["table"] else []
        records[case.block] = dict(
            cost=len(relearn.SCANS) + model["practice"] + int(model["checked"]),
            old=old,
            new=new,
        )
    require(set(ledger.raw) == ledger.seen, "unexpected_trial")
    if source is not None:
        ledger.freeze("extra.json", ledger.raw)
    return records, len(ledger.seen)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("source", type=Path)
    cli.add_argument("sdk", choices=design.SDKS)
    args = cli.parse_args()
    data, n = run(args.root, args.sdk, args.source)
    print(args.sdk, len(data), "blocks", n, "practice and evaluation episodes")
