"""Post-review simulation controls. Never select, migrate or deploy a foreign release."""

import argparse
import json
from pathlib import Path

from weftlark.authoring import check
from weftlark.lock import Archive, Refusal, canonical, parse, require

from . import bench, plan, policy
from .study import counts, load, save


def selected(lab):
    """Read the historical evaluated choice, even after the local rollback drill."""
    vault = Archive(lab / "objects")
    selection = parse(vault.read(load(lab, "selection.json")))
    release = parse(vault.read(selection["release_id"]))
    memory = parse(vault.read(release["artifacts"]["memory"]))
    receipt = parse(vault.read(load(lab, "practice.json")["receipt"]))
    proposal = parse(vault.read(receipt["proposal"]))
    offer = parse(vault.read(receipt["offer"]))
    return offer, proposal, policy.validate(memory)


def wrong_recipient(offer, proposal):
    refs = {proposal["payload"], *proposal["tools"].values(), *proposal["knowledge"].values()}
    try:
        check(
            dict(offer=offer, proposal=proposal, current=offer["parent"], inventory=list(refs))
        )
    except Refusal as exc:
        require(str(exc) == "wrong_offer", "unexpected_error")
        return str(exc)
    raise AssertionError("cross-recipient delivery accepted")


def smooth(steps, curve):
    return [[round(1000 * curve(min(k / steps, 1)))] * 2 for k in range(1, policy.STEPS + 1)]


def compare(source, root, sdk):
    own, _, local = selected(root / f"{sdk}-lab")
    (other,) = set(bench.MASSES_G) - {sdk}
    _, proposal, foreign = selected(root / f"{other}-lab")
    refused = wrong_recipient(own, proposal)
    # These separate lab trials have no access to the selection history.
    # The receiver tests just the numeric table in its own new simulation.
    folder = root / f"{sdk}-controls"
    folder.mkdir(exist_ok=False)
    store = Archive(folder / "objects")
    bench.setup(source, sdk)
    evaluations = {}
    conditions = [s for s in plan.PAIRS if s["fault"] == "none"]
    for mode, table in dict(
        local=local,
        swapped=foreign,
        ramp=smooth(12, lambda x: x),
        minimum_jerk=smooth(16, lambda x: x**3 * (10 - 15 * x + 6 * x * x)),
    ).items():
        release = store.publish(bench.config(), bench.behavior(canonical(table)))
        evaluations[mode] = [
            bench.run_trial(store, sdk, s, f"{sdk}.{mode}.{i}", release)
            for i, s in enumerate(conditions)
        ]
    save(folder, "controls.json", dict(refusal=refused, rows=evaluations))
    return {name: counts(rows) for name, rows in evaluations.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("root", type=Path)
    parser.add_argument("sdk", choices=bench.MASSES_G)
    args = parser.parse_args()
    print(json.dumps(compare(args.source, args.root, args.sdk)))
