"""Audit a complete saved rail batch offline. Requires only standard Python and protocol."""

import argparse
import json
from dataclasses import asdict
from pathlib import Path

from weftlark.sim import archive
from weftlark.sim.audit import audit
from weftlark.sim.episode import Experiment
from weftlark.sim.evidence import Sensors
from weftlark.sim.matrix import CHECK_DRAG, SEEDS, STEPS_NS, cases
from weftlark.sim.mechanics import Fixture
from weftlark.sim.qualification import restore, retain
from weftlark.sim.skill import Program

from .python_peer import ScopedPeer


def expected(meta, initial, retained):
    for i, drag in enumerate((45, *CHECK_DRAG)):
        setup = Experiment(
            "", Fixture(drag=drag), Sensors(0, 0), initial, habit=retained if i else None
        )
        yield "mujoco", "qualification" if i else "discovery", None, setup
    for engine in meta["engines"]:
        for step in meta["steps_ns"]:
            for seed in meta["seeds"]:
                for case in cases(seed, step):
                    yield engine, case.name, seed, case.experiment("", initial, retained)


def check(folder):
    def read(name):
        return json.loads((folder / (name + ".json")).read_text())

    meta, card = read("manifest"), read("card")
    seeds, steps = (SEEDS, STEPS_NS) if meta["matrix"] == "full" else ((424242,), (1_000_000,))
    if (
        not meta["complete"]
        or meta["world"] != "simulation"
        or tuple(meta["seeds"]) != seeds
        or tuple(meta["steps_ns"]) != steps
        or meta["cases"] != [case.name for case in cases(seeds[0], steps[0])]
        or meta["engines"] not in (["mujoco"], ["physx"], ["mujoco", "physx"])
    ):
        raise ValueError("incomplete or unexpected design")
    rows, calibration = [], []
    design = expected(meta, Program(read("cold")["selected"]), restore(card))
    paths = sorted((folder / "records").glob("*.json.gz"))
    for path, (engine, name, seed, setup) in zip(paths, design, strict=True):
        record = archive.load(path)
        run = f"{meta['batch']}.{len(rows) + 1:04d}"
        if (
            path.name != run + ".json.gz"
            or record["setup"] != (asdict(setup) | {"run": run})
            or (record["engine"], record["case"], record["seed"]) != (engine, name, seed)
        ):
            raise ValueError(f"{run}: duplicated, missing or incorrect condition")
        peer = ScopedPeer(run)
        for packet, reply in record["events"]:
            if peer.process(json.dumps(packet, allow_nan=False)) != reply:
                raise ValueError(f"{run}: archived reply disagrees with Python peer")
        audit(record)
        rows.append(archive.summary(record))
        if seed is None:
            calibration.append(record)
    if retain(calibration[0], calibration[1:]) != card:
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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    check(parser.parse_args().folder)
