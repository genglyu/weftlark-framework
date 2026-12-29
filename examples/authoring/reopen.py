"""A new authoring task after a verifier discovers a gap in the available skills."""

import argparse
import json
import sys
from pathlib import Path

from weftlark import authoring
from weftlark.learning import History
from weftlark.lock import Archive, canonical, parse, require

from . import bench, plan, policy, study
from .calibration import SDK

# New goals and loads. No case that opened the work order counts as a new test.
PROBES = [plan.scene(m, 11400, -11500) for m in (2160, 2200, 2240)]
TESTS = [
    plan.scene(m, *goal)
    for m in (2165, 2175, 2195, 2205, 2225, 2235)
    for goal in ((-7200, 14300), (12800, -7800), (5900, 9200), (-13600, -14500))
] + [plan.scene(2185, 11000, -11000, fault) for fault in ("silence", "unpowered")]


def gaps(root):
    """Find known task failures even when the local monitor did not ask for help."""
    lab = root / "calibration"
    vault = Archive(lab / "objects")
    frozen = study.load(lab, "frozen.json")
    failures = []
    for choice, group in zip(frozen["choices"], study.load(lab, "test.json"), strict=True):
        if choice is None:
            continue
        for rows in group:
            if any(r["result"] != "failure" for r in rows):
                continue
            for r, release in zip(rows, frozen["releases"], strict=True):
                raw = parse(vault.read(r["evidence"]))
                require(
                    raw["row"] | {"evidence": r["evidence"]} == r and r["release"] == release,
                    "wrong_evidence",
                )
            failures.append(rows[choice])
    require(failures, "no_confirmed_gap")
    require(len({r["release"] for r in failures}) == 1, "separate_failure_domains")
    prior = parse(vault.read(failures[0]["release"]))
    return vault.read(prior["artifacts"]["memory"]), failures


def prepare(root, lab, h):
    old, failures = gaps(root)
    require(all(r["scene"] not in TESTS for r in failures), "repeated_condition")
    base = h.archive.publish(bench.config(), bench.behavior(old))
    parent = h.append(
        h.packet("seed", base, previous=None, actor="lab", reason=b"simulation comparison only")
    )
    rules = parse(study.rules(h)) | dict(
        practice=PROBES,
        holdout=TESTS,
        restart=[],
        diagnostic_sources=[r["evidence"] for r in failures],
    )
    frozen = h.store(rules)
    step = h.archive.publish(bench.config(), bench.behavior(canonical(policy.BASELINE)))
    scans = study.rows_for(h, PROBES, "probe", step)
    donor = root / f"{SDK}-lab"
    public = authoring.reference(
        Archive(donor / "objects"),
        study.load(donor, "practice.json")["receipt"],
        tools=["shape.py"],
    )
    public["robot_config/config.json"] = canonical(bench.config())
    for i, row in enumerate(scans):
        public[f"perception/step{i}.json"] = canonical(bench.observations(h.archive, row))
    brief = (
        b"An independent verifier found terminal position failures on a changed rig. "
        b"No existing table passed those cases. Inspect the previous design tool under "
        b"library/ and use these new measurements to propose a replacement.\n\n"
        + Path(study.__file__).with_name("brief.md").read_bytes()
    )
    offer = authoring.export(
        h,
        root / "redesign-room",
        parent=parent,
        part="memory",
        format=policy.FORMAT,
        brief=brief,
        inputs=public,
    )
    study.save(
        lab,
        "study.json",
        dict(sdk=SDK, parent=parent, base=base, offer=offer, plan=frozen, scans=scans),
    )
    return dict(
        offer=offer, sources=len(failures), unreported=sum(not r["asks"] for r in failures)
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("root", type=Path)
    parser.add_argument("--bin", type=Path, default=Path("target/release"))
    ops = parser.add_subparsers(dest="op", required=True)
    ops.add_parser("prepare")
    ops.add_parser("practice").add_argument("--producer", required=True)
    ops.add_parser("review")
    args = parser.parse_args()
    lab = args.root / "redesign"
    if args.op == "prepare":
        lab.mkdir(exist_ok=False)
    bench.setup(args.source, SDK)
    h = History(
        Archive(lab / "objects"),
        args.bin / "weftlark-learn",
        subject=SDK,
        world="simulation",
        domain=canonical(parse(plan.domain(SDK)) | {"load": [2160, 2240]}),
    )
    if args.op == "prepare":
        result = prepare(args.root, lab, h)
    else:
        job = study.load(lab, "study.json")
        frozen = h.get(job["plan"])
        require(
            frozen["modules"] == parse(study.rules(h))["modules"]
            and frozen["practice"] == PROBES
            and frozen["holdout"] == TESTS,
            "plan_changed",
        )
        if args.op == "practice":
            result = study.practice(
                h,
                lab,
                job,
                args.bin / "weftlark-author",
                args.producer,
                sys.stdin.buffer.read(plan.MESSAGE_LIMIT + 1),
            )
        else:
            result = study.review(h, lab, job)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
