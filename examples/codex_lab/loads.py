"""Matched offline authoring budget across loads. Select before testing, never deploy."""

import argparse
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from examples.authoring import bench, plan, policy, study, transfer
from weftlark.lock import Archive, canonical, digest, require

from . import package, retune

REFERENCE = Path(study.__file__).with_name("reference") / "shape.py"
FIXTURES = tuple(bench.MASSES_G)
LOADS = tuple(range(800, 2601, 200))
GOALS = ((13900, 7200), (-8700, 13700), (5200, -14800), (-12900, -11600))
SHIFTS = {"near": (-3, 3), "far": (-15, 15)}
TOOLS = ("reference", "codex")
STRATEGIES = ("frozen", "first", *TOOLS)


def conditions(load):
    def scene(shift, goal):
        require(load * shift % 100 == 0)
        return plan.scene(load + load * shift // 100, *goal)

    return dict(
        practice=[scene(delta, (11700, -10500)) for delta in (0, -5, 5)],
        withheld={
            band: [scene(delta, goal) for delta in shifts for goal in GOALS]
            for band, shifts in SHIFTS.items()
        },
    )


def design(root, sdk):
    _, _, frozen = transfer.selected(root / f"{sdk}-lab")
    selected = study.load(package.FIXTURE, "results.json")["fixtures"][sdk]
    require(selected["memory"] == digest(canonical(frozen)), "unexpected_baseline")
    prior = study.load(package.FIXTURE.parent / "authoring", "results.json")
    (source,) = {f["tool"] for f in prior["fixtures"]}
    require(digest(REFERENCE.read_bytes()) == source, "changed_reference")
    groups = [conditions(load) for load in LOADS]
    seen = {canonical(case) for g in groups for case in g["practice"]}
    cases = [
        canonical(case) for g in groups for band in g["withheld"].values() for case in band
    ]
    require(not seen.intersection(cases) and len(set(cases)) == len(cases), "reused_case")
    return dict(
        sdk=sdk,
        frozen=frozen,
        tools=dict(reference=source, codex=package.REVIEWED),
        groups=groups,
        rules={
            Path(m.__file__).name: digest(Path(m.__file__).read_bytes())
            for m in (sys.modules[__name__], retune, bench, plan, policy, bench.judge)
        },
    )


def reference(logs, expected):
    """Replay the previously reviewed comparison tool in its original file format."""
    source = REFERENCE.read_bytes()
    require(digest(source) == expected, "changed_reference")
    with TemporaryDirectory() as tmp:
        path = Path(tmp)
        for name in ("skills", "knowledge", "perception", "robot_config"):
            (path / name).mkdir()
        (path / "shape.py").write_bytes(source)
        (path / "robot_config/config.json").write_bytes(canonical(bench.config()))
        for i, log in enumerate(logs):
            (path / f"perception/step{i}.json").write_bytes(canonical(log))
        subprocess.run(
            [sys.executable, "-I", "-B", "-S", "shape.py"],
            cwd=tmp,
            timeout=10,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            check=True,
        )
        return (path / "skills/candidate").read_bytes()


def generate(logs, tools):
    source = package.reviewed()["source"].encode()
    raw = {
        "reference": reference(logs, tools["reference"]),
        "codex": package.generate(source, logs, tools["codex"]),
    }
    tables = {k: policy.candidates(v, budget=plan.BUDGET) for k, v in raw.items()}
    # Neither gets additional practice slots. Preserve both original proposal orders.
    slots = min(map(len, tables.values()))
    return dict(
        proposed={k: len(t) for k, t in tables.items()},
        proposals={k: digest(canonical(t)) for k, t in tables.items()},
        slots=slots,
        tables={k: t[:slots] for k, t in tables.items()},
    )


def choose(tables, practice):
    feasible = [
        item
        for i, (t, rows) in enumerate(zip(tables, practice, strict=True))
        if (item := retune.score(rows, i, t)) is not None
    ]
    return dict(eligible=len(feasible), index=min(feasible)[-1] if feasible else None)


def selections(group, frozen):
    tables = group["candidates"]["tables"]
    values = dict(frozen=frozen, first=tables["codex"][0])
    for tool in TOOLS:
        selected = group["choices"][tool]["index"]
        values[tool] = None if selected is None else tables[tool][selected]
    return values


def run(source, root, out, sdk):
    lab = out / sdk
    lab.mkdir(exist_ok=False)
    store = Archive(lab / "objects")
    spec = design(root, sdk)
    study.save(lab, "design.json", spec)
    bench.setup(source, sdk)

    def play(name, table, scenes):
        release = store.publish(
            bench.config(), bench.behavior(canonical(policy.validate(table)))
        )
        return [
            bench.run_trial(store, sdk, s, f"load.{sdk}.{name}.{i}", release)
            for i, s in enumerate(scenes)
        ]

    training = []
    for j, group in enumerate(spec["groups"]):
        scans = play(f"{j}.scan", policy.BASELINE, group["practice"])
        inputs = [bench.observations(store, r) for r in scans]
        result = generate(inputs, spec["tools"])
        practice = {}
        choices = {}
        for tool, tables in result["tables"].items():
            practice[tool] = [
                play(f"{j}.{tool}.practice.{i}", t, group["practice"])
                for i, t in enumerate(tables)
            ]
            choices[tool] = choose(tables, practice[tool])
        training.append(
            dict(scans=scans, candidates=result, practice=practice, choices=choices)
        )
        print(sdk, LOADS[j], "practice budget per tool", result["slots"], flush=True)
    study.save(lab, "frozen.json", training)
    # Read only the frozen selection in the test phase. There is no new authoring.
    tests = []
    for j, state in enumerate(study.load(lab, "frozen.json")):
        tables = selections(state, spec["frozen"])
        groups = spec["groups"][j]["withheld"]
        tests.append(
            {
                name: {
                    band: play(f"{j}.{name}.{band}", table, cases)
                    for band, cases in groups.items()
                }
                if table is not None
                else None
                for name, table in tables.items()
            }
        )
        print(sdk, LOADS[j], "evaluated", flush=True)
    study.save(lab, "tests.json", tests)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("root", type=Path, help="Verified standard experiment")
    cli.add_argument("out", type=Path)
    cli.add_argument("sdk", choices=FIXTURES)
    args = cli.parse_args()
    run(args.source, args.root, args.out, args.sdk)
