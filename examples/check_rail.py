"""Audit a complete saved rail batch offline. Requires only standard Python and protocol."""

import argparse
import json
import subprocess
from dataclasses import asdict
from pathlib import Path

from weftlark.sim import archive
from weftlark.sim.audit import audit
from weftlark.sim.episode import Experiment
from weftlark.sim.evidence import Sensors
from weftlark.sim.forecast import plan
from weftlark.sim.gate import BINDING
from weftlark.sim.matrix import CHECK_DRAG, DESIGNS
from weftlark.sim.mechanics import TICK_NS, Fixture
from weftlark.sim.qualification import restore, retain
from weftlark.sim.skill import Feedback

from . import default_adapter
from .python_peer import ScopedPeer


def expected(meta, initial, retained):
    design = DESIGNS[meta["matrix"]]
    if design.calibrate:
        for i, drag in enumerate((45, *CHECK_DRAG)):
            setup = Experiment(
                "", Fixture(drag=drag), Sensors(0, 0), initial, habit=retained if i else None
            )
            yield "mujoco", "qualification" if i else "discovery", None, setup, plan
    for engine in meta["engines"]:
        for step in meta["steps_ns"]:
            for seed in meta["seeds"]:
                for case in design.conditions(seed, step):
                    yield (
                        engine,
                        case.name,
                        seed,
                        case.experiment("", initial, retained),
                        case.advisor(),
                    )


def reproduce(record, advisor, legacy):
    """Repeat at the actual decision ticks using only the provider's prefix."""
    decisions = []
    due = None
    for packet, reply in record["events"]:
        event = packet["event"]
        if event["op"] == "ask" and record["setup"]["fault"] not in ("silent", "late"):
            due = int(event["at_ns"]) + 3 * TICK_NS
        if (
            event["op"] == "tick"
            and int(event["at_ns"]) == due
            and reply["result"]["phase"] == "waiting"
        ):
            frames = tuple(
                Feedback(p["command"], p["readings"]["encoder"])
                for p in record["path"][: due // TICK_NS]
            )
            decision = advisor(frames)
            if legacy:
                decision.pop("initial_rmse_um")
                decision.pop("expanded")
            decisions.append(decision)
            due = None
    if decisions != record["decisions"]:
        raise ValueError(f"{record['setup']['run']}: rehearsal differs from available inputs")
    return len(decisions)


def replay(adapter, run, events):
    """Start a fresh peer, feed only archived inputs, check every typed reply."""

    def dump(value):
        return json.dumps(value, allow_nan=False, sort_keys=True, separators=(",", ":"))

    lines = "".join(dump(packet) + "\n" for packet, _ in events)
    process = subprocess.run(
        [adapter, "--scope", run],
        input=lines,
        encoding="utf-8",
        stdout=subprocess.PIPE,
        check=True,
        timeout=30,
    )
    replies = process.stdout.splitlines()
    if len(replies) != len(events):
        raise ValueError(
            f"{run}: {adapter} returned {len(replies)} lines for {len(events)} events"
        )
    for index, ((packet, expected), line) in enumerate(zip(events, replies, strict=True)):
        if dump(json.loads(line)) != dump(expected):
            op = packet["event"]["op"]
            raise ValueError(f"{run}: {adapter} differs at event {index} ({op})")


def check(folder, *, rehearse=False, adapters=()):
    def read(name):
        return json.loads((folder / (name + ".json")).read_text())

    meta = read("manifest")
    design = DESIGNS[meta["matrix"]]
    card = read("card") if design.calibrate else None
    if (
        not meta["complete"]
        or meta["world"] != "simulation"
        or tuple(meta["seeds"]) != design.seeds
        or tuple(meta["steps_ns"]) != design.steps
        or meta["cases"] != design.names
        or meta["binding"] != BINDING | {"revision": design.program.revision}
        or meta["programs_um"] != design.program.steps
        or meta["engines"] not in (["mujoco"], ["physx"], ["mujoco", "physx"])
    ):
        raise ValueError("incomplete or unexpected design")
    rows, calibration = [], []
    initial = design.program(read("cold")["selected"] if design.calibrate else "gentle")
    sequence = expected(meta, initial, restore(card) if design.calibrate else None)
    paths = sorted((folder / "records").glob("*.json.gz"))
    calls = refusals = 0
    for path, (engine, name, seed, setup, advisor) in zip(paths, sequence, strict=True):
        record = archive.load(path)
        run = f"{meta['batch']}.{len(rows) + 1:04d}"
        if (
            path.name != run + ".json.gz"
            or record["setup"] != (asdict(setup) | {"run": run})
            or record["events"][0][0]["event"]["revision"] != design.program.revision
            or (record["engine"], record["case"], record["seed"]) != (engine, name, seed)
        ):
            raise ValueError(f"{run}: duplicated, missing or incorrect condition")
        peer = ScopedPeer(run)
        for adapter in adapters:
            replay(adapter, run, record["events"])
        for packet, reply in record["events"]:
            refusals += int(reply["result"] is None or not reply["result"]["ok"])
            if peer.process(json.dumps(packet, allow_nan=False)) != reply:
                raise ValueError(f"{run}: archived reply disagrees with Python peer")
        audit(record)
        if rehearse:
            calls += reproduce(record, advisor, "extra_drag" not in meta)
        rows.append(archive.summary(record))
        if seed is None:
            calibration.append(record)
    if design.calibrate and retain(calibration[0], calibration[1:]) != card:
        raise ValueError("retained procedure lacks matching calibration")
    for name, data in [("trials", rows), ("summary", archive.aggregate(rows))]:
        if (folder / (name + ".csv")).read_text(encoding="utf-8") != archive.table(data):
            raise ValueError(f"inconsistent {name} table")
    totals = {k: sum(row[k] for row in rows) for k in ("events", "writes", "false_accept")}
    if (
        len(rows) != meta["runs"]
        or any(meta[k] != v for k, v in totals.items())
        or totals["false_accept"]
    ):
        raise ValueError("bad counts or false success")
    print(
        f"Verified {len(calibration)} calibration and {len(rows) - len(calibration)} evaluation runs"
    )
    print(totals)
    for adapter in adapters:
        print(f"{adapter}: all replies match, including {refusals} refusals")
    if rehearse:
        print(f"Reproduced {calls} advice computations from encoder and command prefixes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument(
        "--rehearse",
        action="store_true",
        help="Repeat the recorded advice computations with MuJoCo",
    )
    parser.add_argument(
        "--native",
        type=Path,
        nargs="?",
        action="append",
        default=[],
        const=default_adapter(),
        help="Also replay all inputs with a native adapter (default: Cargo release). Repeatable.",
    )
    args = parser.parse_args()
    check(args.folder, rehearse=args.rehearse, adapters=args.native)
