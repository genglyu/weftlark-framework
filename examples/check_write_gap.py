"""Offline checks of the SLAM exposure tables. The archive supplies data, never code."""

import argparse
import json
from bisect import bisect_left
from collections import defaultdict
from itertools import pairwise
from pathlib import Path

from examples.check_dependencies import clock_path, compare, digest, lines, rows
from examples.lifecycle_peer import membership, use
from examples.shared_dependencies import MS, bindings
from examples.write_gap import replay
from weftlark.capability import resolve

HERE = Path(__file__).resolve().parents[1] / "docs/validation/hotplug"
INDEX = "62eb8c0d5b09fdea15430431018ca703b43965b0f8a5ee08af524bb29a824e64"
INPUTS = {
    "inputs/postcheck.json": "3ace11e541cb8ec65a11e0b11262fd72db2a2e919c235fd2b6b28d52cf881581",
    "data/postcheck/phases.csv": "26da84481366febf54c11e701a55e70bcc2209a2e78ea9bdeda24bc699ecac37",
    "data/postcheck/summary.csv": "376d8cfa8f943204674c00f50c025a2b88c840ee01676fdc7779aadd6fe27634",
    "data/postcheck/proof.json": "5565303db776ee506cb091e2ecbce32d38652089ca207aa42cd1fbb76f238c0e",
}


def readback(root, target):
    """Keep the old protocol input counts distinct from the counterfactual checks."""
    data = root / "data"
    catalog = data / "joint/readback.csv"
    if digest(catalog) != INDEX:
        raise ValueError("unexpected readback index")
    refs = {"use": (use, 256), "membership": (membership, 4), "capability": (resolve, 32)}
    counts = {}
    for entry in rows(catalog):
        stage, profile = entry["stage"], entry["profile"]
        key = stage + "/" + profile
        assert key not in counts
        for suffix, col in (("inputs", "before"), ("outputs", "original")):
            if digest(data / f"{key}-{suffix}.jsonl") != entry[col]:
                raise ValueError(f"unexpected {key} {suffix}")
        n = sum(1 for _ in compare(data / stage, target, profile, *refs[profile]))
        assert str(n) == entry["n"] == entry["same"]
        counts[key] = n
    assert len(counts) == 13 and sum(counts.values()) == 33915
    peer = (data / "joint/peer.json").read_bytes()
    assert peer == (HERE / "station.json").read_bytes()
    return dict(index=INDEX, records=counts, station_sha256=digest(HERE / "station.json"))


def exposed(units, gap, lag, offset, loss):
    """Direct event ordering. A notice at the final veto point wins the tie."""
    notice = None if lag is None else loss + lag
    return [i for i, c in units if loss <= c + gap and (notice is None or c + offset < notice)]


def profile(units, gap, lag, offset, fixed, horizon):
    """Count check times c in [f-gap, f+lag-offset), including all integer f.

    This reverses the archive's construction (it sweeps intervals in f).
    Only the two ends of the sorted slice can change the result.
    """
    assert 0 <= offset <= gap and (lag is None or lag >= 0)
    times = sorted(c for _, c in units)
    assert 0 <= fixed <= horizon and max(times) + gap <= horizon

    def count(f):
        right = len(times) if lag is None else bisect_left(times, f + lag - offset)
        return right - bisect_left(times, f - gap)

    edges = {c + gap for c in times}
    if lag is not None:
        edges.update(c + offset - lag for c in times)
    cuts = sorted({0, horizon + 1} | {t + 1 for t in edges if 0 <= t < horizon})
    peak = weighted = nonzero = 0
    first = ""
    for a, b in pairwise(cuts):
        n = count(a)
        assert 0 <= n <= len(units) and count(b - 1) == n
        weighted += (b - a) * n
        if n:
            nonzero += b - a
        if n > peak:
            peak, first = n, a

    probes = {0, fixed, horizon}
    for t in edges:
        probes.update(q for q in (t - 1, t, t + 1) if 0 <= q <= horizon)
    for f in probes:
        assert count(f) == len(exposed(units, gap, lag, offset, f))
    ids = exposed(units, gap, lag, offset, first) if peak else []
    assert len(ids) == peak
    return dict(
        fixed=count(fixed),
        peak=peak,
        first_peak_ns=first,
        nonzero_ticks=nonzero,
        possible_ticks=horizon + 1,
        weighted_ticks=weighted,
        peak_units=" ".join(f"{i:02d}" for i in ids),
    ), len(probes)


def table(records, expected):
    actual = next(records)
    assert actual == {k: str(v) for k, v in expected.items()}, (expected, actual)


def timeline(site, chosen):
    start = int(site["start"])
    cells = defaultdict(list)
    for i, (unit, bound) in enumerate(zip(site["units"], chosen, strict=True)):
        assert bound["plan"] == unit["resolved"]
        source = clock_path(bound)[-1]["member"]
        cells[source].append((i, int(unit["point"]) - start))
    return cells


def verify(root, target, traces=None):
    data = root / "data"
    files = {name: digest(root / name) for name in INPUTS}
    if files != INPUTS:
        raise ValueError("unexpected postcheck fixture")
    spec = json.loads((root / "inputs/postcheck.json").read_text())
    proof = json.loads((data / "postcheck/proof.json").read_text())
    assert spec["kind"] == "offline_sensitivity_only" and proof["actual_write"] is None
    reference = json.loads((HERE / "dependencies.json").read_text())
    phases = rows(data / "postcheck/phases.csv")
    summaries = rows(data / "postcheck/summary.csv")
    fixed = proof["original_event"]
    totals = defaultdict(int)
    for layout, size in (("one", 64), ("zoned", 4), ("private", 1)):
        name = f"data/dependency/{layout}-site.jsonl"
        if digest(root / name) != reference["sha256"][name]:
            raise ValueError(f"unexpected selection data for {layout}")
        (site,) = lines(root / name)
        chosen = bindings(site, 5)
        cells = timeline(site, chosen)
        times = dict(pair for group in cells.values() for pair in group)
        assert len(times) == len(set(times.values())) == 64
        assert all(len(group) == size for group in cells.values())
        assert times[1] == fixed == reference["checks"]["at"] - int(site["start"])
        original = clock_path(chosen[1])[-1]["member"]
        totals["sources"] += len(cells)
        for gap in spec["gaps_ns"]:
            horizon = max(times.values()) + gap
            assert int(site["start"]) + horizon < int(site["until"])
            for delay in spec["lags_ns"]:
                lag = None if delay == "silent" else delay
                for mode, offset in (("initial", 0), ("reread", gap)):
                    values = {}
                    for source, units in sorted(cells.items()):
                        metrics, n = profile(units, gap, lag, offset, fixed, horizon)
                        params = dict(topology=layout, lag_ns=delay, gap_ns=gap, mode=mode)
                        table(phases, dict(**params, owner=source, unit_count=size, **metrics))
                        values[source] = metrics
                        totals["rows"] += 1
                        totals["boundary_comparisons"] += n
                    owner = max(values, key=lambda s: values[s]["peak"])
                    at = values[original]
                    best = values[owner]
                    table(
                        summaries,
                        dict(
                            **params,
                            original=at["fixed"],
                            max_for_original_owner=at["peak"],
                            max_any_owner=best["peak"],
                            example=owner,
                            example_loss_ns=best["first_peak_ns"],
                            peak_units=best["peak_units"],
                        ),
                    )
                    totals["examples"] += 1
                    if gap == 0 and delay in (0, 1_500_000, "silent"):
                        (old,) = [
                            v
                            for v in reference["cases"]
                            if v["layout"] == layout
                            and v["loss"] == "reference"
                            and v["lag"] == str(delay)
                        ]
                        assert at["fixed"] == old["stale"]
                        totals["links_to_existing"] += 1
        if layout == "one":
            demo = common(
                target / "shared-dependencies",
                site,
                chosen,
                original,
                cells[original],
                fixed,
                traces,
            )

    assert next(phases, None) is None and next(summaries, None) is None
    for key in ("sources", "rows", "examples", "links_to_existing"):
        assert proof[key] == totals[key]
    return dict(sha256=files, audit=dict(totals), shared=demo, readback=readback(root, target))


def common(binary, site, chosen, source, units, fixed, traces):
    """Replay selected witnesses in Rust. Compare all policies at the same f."""
    base = int(site["start"])
    gap, delay = MS, 1_500_000
    offsets = [0, gap // 2, gap]
    horizon = max(c for _, c in units) + gap
    peaks = [profile(units, gap, delay, b, fixed, horizon)[0] for b in offsets]

    # Compare the same failure instant. A second directory read helps exactly
    # when a notice reaches this unit after c but no later than w.
    def saved(f):
        return sum(c < f + delay <= c + gap for _, c in units)

    starts = sorted({0} | {c - delay + 1 for _, c in units if c >= delay})
    most_saved = max(starts, key=saved)
    witnesses = [(f, delay, "live") for f in [fixed, *(p["first_peak_ns"] for p in peaks)]]
    witnesses.append((most_saved, delay, "live"))
    witnesses.extend((fixed + gap + d, 1, "live") for d in (-1, 0, 1))
    witnesses.extend(
        (fixed + gap, lag, feed)
        for lag, feed in ((0, "live"), (None, "live"), (delay, "missing"), (delay, "old"))
    )
    details = []
    for f, lag, feed in witnesses:
        result = replay(binary, site, chosen, source, base + f, lag, gap, feed, mid=gap // 2)
        assert len(result["checks"]) == len(units) * len(offsets)
        if traces is not None:
            print(json.dumps(result, sort_keys=True), file=traces)
        misses = []
        unknown = []
        for offset in offsets:
            checks = [
                row
                for row in result["checks"]
                if int(row["last_block_ns"]) - int(row["first_check_ns"]) == offset
            ]
            assert len(checks) == len(units)
            expected = exposed(units, gap, lag, offset, f)
            assert {row["job"] for row in checks if row["directory_only_miss"]} == {
                site["units"][i]["job"] for i in expected
            }
            misses.append(len(expected))
            unknown.append(sum(row["decision"] == "unknown" for row in checks))
        assert misses == sorted(misses, reverse=True)
        if lag == delay:
            assert misses[0] - misses[-1] == saved(f) <= saved(most_saved)
        details.append(dict(f_ns=f, lag_ns=lag, feed=feed, missed=misses, unknown=unknown))
    return dict(
        time_origin_ns=base,
        fixed_ns=fixed,
        gap_ns=gap,
        lag_ns=delay,
        veto_offsets_ns=offsets,
        peaks=peaks,
        most_prevented=dict(first_f_ns=most_saved, count=saved(most_saved)),
        witnesses=details,
        actual=None,
        checks=len(witnesses) * len(units) * len(offsets),
    )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--trace", type=Path)
    args = parser.parse_args()
    if args.trace:
        with args.trace.open("x", encoding="utf-8") as output:
            report = verify(args.archive, args.target, output)
    else:
        report = verify(args.archive, args.target)
    print(json.dumps(report, sort_keys=True, indent=2))
