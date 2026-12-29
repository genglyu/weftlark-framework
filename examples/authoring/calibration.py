"""Separate load-shift experiment, outside the original qualified domains.

A new workspace gets two previous design notebooks. Its author sees no new
calibration traces. Freeze all choices before running any comparison goals.
This diagnostic study never promotes a release.
"""

import argparse
import json
import sys
from pathlib import Path

from weftlark import authoring
from weftlark.learning import History
from weftlark.lock import Archive, canonical, parse, require

from . import bench, judge, plan, policy
from .study import load, save

SDK = "SharpaWave"
LOADS = tuple(range(800, 2201, 200))
GOALS = ((14300, 7800), (-9100, 13400), (6100, -14200), (-11800, -11900))
LABELS = ("light", "heavy", "combined")
TASK = b"""# Reuse two design notebooks

Read the two prior candidate sets and knowledge records under perception/.
There is no measurement from today's assembly. Use the same slide.ratios.v1
table format. Keep the best predicted table from each notebook, minimizing
the maximum of tail error / 300 and speed / 4000 over both axes. Produce one
additional common table by combining the two single cancellation responses.
Each table has 20 pairs of integer per-mille gains, with a final four-tick
hold at [1000, 1000]. Return {"tables": [light, heavy, combined]} in
skills/candidate and package your tool and rationale as described in AGENTS.md.
No prior result qualifies any table here.
"""


def prepare(root, lab, room, binaries):
    lab.mkdir(exist_ok=False)
    h = history(lab, binaries)
    base = h.archive.publish(bench.config(), bench.behavior(canonical(policy.BASELINE)))
    seed = h.append(h.packet("seed", base, previous=None, actor="lab", reason=b"new rig"))
    public = {"robot_config/config.json": canonical(bench.config())}
    for name, sdk in zip(LABELS[:2], bench.MASSES_G, strict=True):
        src = root / f"{sdk}-lab"
        source = Archive(src / "objects")
        record = parse(source.read(load(src, "practice.json")["receipt"]))
        proposal = parse(source.read(record["proposal"]))
        public[f"perception/{name}.json"] = canonical(
            dict(
                proposal=record["proposal"],
                motion=parse(source.read(proposal["payload"])),
                knowledge=parse(source.read(proposal["knowledge"]["modes.json"])),
            )
        )
    rules = h.archive.put(Path(__file__).read_bytes())
    offer = authoring.export(
        h,
        room,
        parent=seed,
        part="memory",
        format=policy.FORMAT,
        brief=TASK,
        inputs=public,
    )
    save(lab, "experiment.json", dict(offer=offer, rules=rules, base=base))


def history(lab, binaries):
    return History(
        Archive(lab / "objects"),
        binaries / "weftlark-learn",
        subject="new.slides",
        world="simulation",
        domain=b"exploratory.loads.1",
    )


def choose(scores):
    """Only measured practice findings enter. No load, goal ID or evaluation label."""
    viable = [
        (max(s["error_um"] / policy.TOLERANCE, s["speed_um_s"] / judge.SPEED), i)
        for i, s in enumerate(scores)
        if s["target"] == s["constraints"] == s["history"] == "pass"
    ]
    return min(viable)[1] if viable else None


def evaluate(source, lab, binaries, producer):
    h = history(lab, binaries)
    experiment = load(lab, "experiment.json")
    require(h.archive.read(experiment["rules"]) == Path(__file__).read_bytes(), "plan_changed")
    receipt = authoring.receive(
        h,
        binaries / "weftlark-author",
        active_offer=experiment["offer"],
        message=sys.stdin.buffer.read(plan.MESSAGE_LIMIT + 1),
        max_bytes=plan.MESSAGE_LIMIT,
        producer=producer,
    )
    p = h.get(h.get(receipt)["proposal"])
    tables = policy.candidates(h.archive.read(p["payload"]), budget=len(LABELS))
    require(len(tables) == len(LABELS), "wrong_bank")
    releases = [
        h.archive.publish(
            bench.config(), bench.behavior(canonical(t)), parent=experiment["base"]
        )
        for t in tables
    ]
    bench.setup(source, SDK)

    def test(s, name):
        return [
            bench.run_trial(h.archive, SDK, s, f"shift.{name}.{j}", release)
            for j, release in enumerate(releases)
        ]

    probes = [
        test(plan.scene(load_value, 9500, -11200), f"probe.{i}")
        for i, load_value in enumerate(LOADS)
    ]
    choices = [choose([r["grade"] for r in group]) for group in probes]
    save(
        lab,
        "frozen.json",
        dict(receipt=receipt, releases=releases, probes=probes, choices=choices),
    )
    pairs = [
        [
            test(plan.scene(mass + offset, *goal), f"test.{i}.{j}.{k}")
            for j, goal in enumerate(GOALS)
            for k, offset in enumerate((-20, 20))
        ]
        for i, mass in enumerate(LOADS)
    ]
    save(lab, "test.json", pairs)
    require(len(h.history()) == 1, "unrequested_selection")
    return summarize(choices, pairs)


def summarize(choices, pairs):
    rows = []
    for mass, chosen, group in zip(LOADS, choices, pairs, strict=True):
        fixed = [sum(plan.acceptable(r) for r in runs) for runs in zip(*group, strict=True)]
        rows.append(
            dict(
                load=mass,
                total=len(group),
                fixed=fixed,
                choice=None if chosen is None else LABELS[chosen],
                local=0 if chosen is None else fixed[chosen],
            )
        )
    return dict(
        total=sum(r["total"] for r in rows),
        fixed={label: sum(r["fixed"][i] for r in rows) for i, label in enumerate(LABELS)},
        local=sum(r["local"] for r in rows),
        abstained=sum(r["total"] for r in rows if r["choice"] is None),
        groups=rows,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--bin", type=Path, default=Path("target/release"))
    ops = parser.add_subparsers(dest="op", required=True)
    ops.add_parser("prepare")
    run = ops.add_parser("evaluate")
    run.add_argument("source", type=Path)
    run.add_argument("--producer", required=True)
    args = parser.parse_args()
    lab = args.root / "calibration"
    if args.op == "prepare":
        prepare(args.root, lab, args.root / "combined-room", args.bin)
    else:
        print(json.dumps(evaluate(args.source, lab, args.bin, args.producer)))
