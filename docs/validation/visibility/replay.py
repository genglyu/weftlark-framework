"""Re-read existing stationary visibility records. No SLAM imports or live interfaces."""

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from ..assistance.archive import packed, rows
from . import active, copies, guards
from .archive import Review, cli, verify
from .scans import Scene


def alternate(scene, folder, base, copy):
    cases = defaultdict(dict)
    for row in rows(folder / "results.jsonl"):
        case, policy = row["case"], row["arm"]
        assert policy not in cases[case] and row["layout"] == case.split("-")[-1]
        cases[case][policy] = row
    stats = defaultdict(Counter)
    layout = defaultdict(Counter)
    low, high = scene.alt["seeds"]
    assert set(cases) == {f"{n}-{k}" for n in range(low, high + 1) for k in scene.alt["scenes"]}
    checks = 0
    for case, results in sorted(cases.items()):
        trace = packed(folder / "traces" / (case + ".json.gz"))
        assert trace["case"] == case
        checks += active.review(scene, case, trace, results, trace["bids"], base, copy, stats)
        for k in ("D", "E", "DE", "ED"):
            layout[results[k]["layout"]][k] += results[k]["score"]
    assert [stats[k]["verified_localization"] for k in ("D", "E", "DE", "ED")] == [
        126,
        185,
        192,
        190,
    ]
    assert stats["DE_unknown_after_D"]["retain_unresolved"] == 126
    assert stats["DE_unknown_after_first"]["retain_unresolved"] == 193
    return dict(scenes=len(cases), checks=checks, policies=stats, active_per_64=layout)


def plate(scene, data, base, copy, view, checks_for_origins):
    totals, stats, batches = defaultdict(Counter), defaultdict(Counter), {}
    checks = 0
    for name in ("seeds", "repeat"):
        folder = data / ("loss-plate-" + name)
        batch = Counter()
        low, high = scene.mask[name]
        for seed, row in zip(
            range(low, high + 1), rows(folder / "outcomes.jsonl"), strict=True
        ):
            assert row["seed"] == seed
            case = str(seed)
            trace = packed(folder / "traces" / (case + ".json.gz"))
            branches = copies.audit(scene, case, trace, row, view, totals)
            results = row["answers"]
            checks += active.review(
                scene,
                case,
                trace,
                results,
                row["raw"],
                base,
                copy,
                stats,
                branches,
                checks_for_origins,
            )
            for k in ("baseline", "static_copy"):
                batch[k] += results[k]["correct"]
        batches[name] = batch
    assert [stats[k]["verified_localization"] for k in ("baseline", "static_copy")] == [1, 127]
    assert stats["exit_unknown"]["retain_unresolved"] == 128
    assert view.count == 1280
    return dict(
        scenes=128, checks=checks, policies=stats, active_per_64=batches, streams=totals
    )


def visibility(root, target):
    scene = Scene(root)
    binary = target / "weftlark-visibility"
    with (
        cli(binary) as check,
        cli(binary, "--view") as inspect,
        cli(binary, "--origins") as link,
    ):
        base, copy, view = Review(check), Review(check), Review(inspect)
        linked, controls = Review(link), Review(link)
        alt = alternate(scene, root / "data/loss-alternate", base, copy)
        plates = plate(scene, root / "data", base, copy, view, (linked, controls))
        assert linked.count == 385 and controls.count == 2
        all_rows = sum((*alt["policies"].values(), *plates["policies"].values()), Counter())
        held = all_rows["claim_D"] + all_rows["claim_E"]
        success = all_rows["verified_localization"]
        assert held == 2233 and held + all_rows["no_claim"] == base.count == 256 * 13 + 128 * 8
        assert copy.count == held - all_rows["retain_unresolved"] == 1786
        assert (
            success == 1257
            and success + all_rows["unknown_coverage"] + all_rows["sampling_unavailable"]
            == copy.count
        )
        return dict(
            alternate=alt,
            plate=plates,
            view=dict(view.summary(), raw=128 * 2 * 3, copies=128 * 2 * 2),
            origins=dict(linked.summary(), without_exit=256, hypothetical_exit=129),
            reused=controls.summary(),
            without_exit=dict(base.summary(), held=held, recovery_unknown=base.count),
            hypothetical_exit=dict(
                copy.summary(), recovered=success, recovery_unknown=copy.count - success
            ),
        )


def main():
    if not __debug__:
        raise SystemExit("Validation requires assertions. Disable Python optimization.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("bin", type=Path)
    args = parser.parse_args()
    root, target = args.archive.resolve(), args.bin.resolve()
    sources = verify(root)
    reports, history = guards.history(root, target)
    result = dict(
        sources=sources,
        history=history,
        guards=guards.audit(root, target, reports),
        **visibility(root, target),
    )
    print(json.dumps(result, sort_keys=True, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
