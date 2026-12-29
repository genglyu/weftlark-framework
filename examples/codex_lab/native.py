"""Replay trusted, audited slide observations through a standalone Rust LocalSkill.

The child receives just a table, goal and quantized sensor stream. The expected
commands, interruption record and simulation truth remain in the parent.
"""

import argparse
import json
import subprocess
from pathlib import Path

from examples.authoring import policy, study
from weftlark.lock import Archive, canonical, digest, parse, require

from . import loads, package, physics


def archives(kind, root):
    if kind == "standard":
        yield from physics.archives(root)
        return
    for sdk in loads.FIXTURES:
        folder = root / sdk
        if kind == "matched":
            for name in ("frozen.json", "tests.json"):
                yield Archive(folder / "objects"), study.load(folder, name)
        else:
            extra = folder / "budget"
            yield Archive(extra / "objects"), study.load(extra, "extra.json")


def fixture(store, row):
    record = parse(store.read(row["evidence"]))
    require(record["row"] | dict(evidence=row["evidence"]) == row, "changed_row")
    log = record["log"]
    release = parse(store.read(row["release"]))
    raw = store.read(release["artifacts"]["memory"])
    readings = {e["now"]: e["values"] for e in log if e["op"] == "observe"}
    writes = [e["values"] for e in log if e["op"] == "commit"]
    asks = [e["reason"] for e in log if e["op"] == "ask"]
    require(
        row["commands"] == row["receipts"] == len(writes)
        and row["asks"] == asks
        and len(asks) <= 1,
        "wrong_record",
    )
    n = len(writes) + len(asks)
    packet = dict(
        table=policy.validate(parse(raw)),
        goal=row["scene"]["goal"],
        samples=[readings.get(i * policy.TICK) for i in range(n)],
    )
    return canonical(packet), dict(request=asks[0] if asks else None, writes=writes)


def check(binary, kind, root, count):
    inputs, expected = [], []
    pins, tables = set(), set()
    for store, blob in archives(kind, root):
        for row in physics.records(blob):
            require(row["pin"] not in pins, "duplicate")
            pins.add(row["pin"])
            packet, result = fixture(store, row)
            tables.add(digest(canonical(parse(packet)["table"])))
            inputs.append(packet)
            expected.append(result)
    require(len(expected) == count, "missing_runs")
    output = subprocess.run(
        [binary], input=b"\n".join(inputs) + b"\n", capture_output=True, timeout=60, check=True
    )
    for reply, result in zip(output.stdout.splitlines(), expected, strict=True):
        require(canonical(parse(reply)) == canonical(result), "rust_mismatch")
    return dict(
        episodes=count,
        tables=len(tables),
        writes=sum(len(x["writes"]) for x in expected),
        requests=sum(x["request"] is not None for x in expected),
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("binary", type=Path)
    cli.add_argument("--standard", type=Path)
    cli.add_argument("--loads", type=Path)
    cli.add_argument("--stopping", type=Path)
    cli.add_argument("--watch", type=Path, help="Baseline half of the fresh alarm pairs")
    cli.add_argument("--relearn", type=Path)
    cli.add_argument("--versions", type=Path)
    cli.add_argument("--small-move", type=Path)
    cli.add_argument("--compare", type=Path)
    args = cli.parse_args()
    report = {}
    for kind, folder, file, key in (
        ("standard", args.standard, "results.json", "episodes"),
        ("matched", args.loads, "loads.json", "episodes"),
        ("extra", args.loads, "budget.json", "extra_episodes"),
        ("stopping", args.stopping, "stopping.json", "episodes"),
        ("watch", args.watch, "watch.json", "pairs"),
        ("relearn", args.relearn, "relearn.json", "episodes"),
        ("versions", args.versions, "versions.json", "episodes"),
        ("small_move", args.small_move, "small_move.json", "episodes"),
    ):
        if folder:
            report[kind] = check(
                args.binary, kind, folder, study.load(package.FIXTURE, file)[key]
            )
    require(report, "no_archives")
    if args.compare:
        expected = parse(args.compare.read_bytes())
        require(all(expected[k] == v for k, v in report.items()), "changed_replay")
    print(json.dumps(report, sort_keys=True, indent=2))
