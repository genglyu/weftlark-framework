"""Rerunnable isolated mission and swarm fixtures. No networking, drivers or production writes."""

import argparse
import csv
from collections import Counter, defaultdict
from pathlib import Path

from examples.swarm.audit import audit
from examples.swarm.cell import OUTCOMES, exercise
from examples.swarm.feedback import measure
from examples.swarm.ring import (
    JOBS,
    RADII,
    ROUNDS,
    SCENES,
    SEEDS,
    SIZES,
    Setup,
    run_name,
    simulate,
)
from weftlark.lock import canonical, digest, require


def save(out, items):
    with out.open("x", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(items[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(items)


def compare(out, binary):
    data = []
    with (out / "native.jsonl").open("xb") as stream:
        for name, expected in OUTCOMES.items():
            trials = []
            r = exercise(binary, name, trials.append)
            require((r["result"], bool(r["held"])) == expected, "fixture_regression")
            require(all(t["pin"] == r["pin"] for t in trials), "wrong_pin")
            for t in trials:
                stream.write(canonical(t) + b"\n")
            (out / (name + ".json")).write_bytes(canonical(r) + b"\n")
            data.append(
                dict(
                    scenario=name,
                    lanes=len(trials),
                    messages=sum(len(t["timeline"]) for t in trials),
                    passed=sum(t["verdict"] == "success" for t in trials),
                    feed=r["grades"]["feed"],
                    inspect=r["grades"]["inspect"],
                    returned=r["grades"]["return"],
                    job=r["result"],
                    held=len(r["held"]),
                    reason=r["reason"],
                )
            )
    save(out / "cell.csv", data)


def run(out, sizes, seeds, modes=RADII):
    records = []
    totals = defaultdict(Counter)
    root = out / "events"
    root.mkdir()
    for n in sizes:
        for scene in SCENES:
            for seed in seeds:
                config = Setup.create(n, seed, scene)
                for radius in modes:
                    name = run_name(config, radius)
                    events, cost = simulate(config, radius)
                    require(
                        (events, cost) == simulate(config, radius, reverse=True),
                        "order_dependent",
                    )
                    stats = audit(config, radius, events, ROUNDS, JOBS)
                    if scene == "normal":
                        require(stats["completed"] == n * JOBS, "nominal_regression")
                    if scene == "missing":
                        require(stats["held"] == 1, "lost_occupation")
                    counts = {
                        k: cost[k]
                        for k in (
                            "requests",
                            "bids",
                            "accepts",
                            "hop_messages",
                            "station_messages",
                        )
                    }
                    raw = (
                        canonical(
                            dict(
                                run=name,
                                size=n,
                                scene=scene,
                                seed=seed,
                                radius=radius,
                                disabled=sorted(config.disabled),
                                lost=config.lost,
                                events=events,
                                cost=counts,
                            )
                        )
                        + b"\n"
                    )
                    (root / (name + ".json")).write_bytes(raw)
                    records.append(
                        dict(
                            cells=n,
                            units=5 * n,
                            scene=scene,
                            seed=seed,
                            radius=radius,
                            run=name,
                            **stats,
                            **counts,
                            trace=digest(raw),
                        )
                    )
                    counter = totals[n, scene, radius]
                    counter.update(
                        dict(
                            runs=1,
                            **counts,
                            **{
                                k: v
                                for k, v in stats.items()
                                if k not in ("last_slot", "max_wait")
                            },
                        )
                    )
            print(f"{n:3} cells  {len(records):4} runs", flush=True)
    save(out / "trials.csv", records)
    save(
        out / "summary.csv",
        [
            dict(cells=n, units=n * 5, scene=scene, radius=r, **group)
            for (n, scene, r), group in totals.items()
        ],
    )


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("binary", type=Path)
    cli.add_argument("out", type=Path)
    cli.add_argument("--smoke", action="store_true")
    cli.add_argument("--extension", action="store_true")
    args = cli.parse_args()
    args.out.mkdir()
    compare(args.out, str(args.binary.resolve()))
    run(args.out, (1, 4) if args.smoke else SIZES, SEEDS[:1] if args.smoke else SEEDS)
    if args.extension:
        adaptive = args.out / "demand"
        follow = args.out / "paired"
        adaptive.mkdir()
        follow.mkdir()
        run(
            adaptive,
            (1, 4) if args.smoke else SIZES,
            SEEDS[:1] if args.smoke else SEEDS,
            ("demand",),
        )
        run(
            follow,
            (16,) if args.smoke else (16, 64, 256),
            range(73900, 73901 if args.smoke else 73916),
            (2, "demand"),
        )
        paired(args.out, adaptive)
        paired(follow, follow)
        if not args.smoke:
            measure(args.out, save)


def paired(baseline, candidate):
    def trials(root, mode):
        with (root / "trials.csv").open() as f:
            return {
                (x["cells"], x["scene"], x["seed"]): x
                for x in csv.DictReader(f)
                if x["radius"] == mode
            }

    a, b = trials(baseline, "2"), trials(candidate, "demand")
    require(a.keys() == b.keys(), "unpaired")
    items = []
    for (n, scene, seed), x in a.items():
        y = b[n, scene, seed]
        metrics = (
            "completed",
            "held",
            "last_slot",
            "max_wait",
            "station_messages",
            "hop_messages",
        )
        items.append(
            dict(cells=n, scene=scene, seed=seed, **{k: int(y[k]) - int(x[k]) for k in metrics})
        )
    save(candidate / "difference.csv", items)


if __name__ == "__main__":
    main()
