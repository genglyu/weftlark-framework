"""Run a discrete-time, fully simulated Weftlark transfer with two protocol peers."""

import argparse
import hashlib
import json
import platform
import subprocess
import uuid
from contextlib import nullcontext
from pathlib import Path

from weftlark.sim import archive
from weftlark.sim.audit import audit
from weftlark.sim.episode import Experiment, run
from weftlark.sim.evidence import (
    DWELL,
    LAG_LIMIT,
    PEAK_LIMIT,
    POSITION_LIMIT,
    SPEED_LIMIT,
    STATION_UM,
    Sensors,
)
from weftlark.sim.forecast import EXTRA_DRAG, FIT_LIMIT_UM, HYPOTHESES, plan
from weftlark.sim.gate import BINDING, CHANNELS, DEADLINE_NS
from weftlark.sim.matrix import CHECK_DRAG, DESIGNS
from weftlark.sim.mechanics import TICK_NS, Fixture, MuJoCo
from weftlark.sim.qualification import candidate, restore, retain
from weftlark.sim.skill import WARNING_UM, Program
from weftlark.sim.transport import IMAGE, PhysX

from . import default_adapter
from .python_peer import ScopedPeer

ROOT = Path(__file__).resolve().parents[1]


def revision(path):
    def git(*items):
        return subprocess.check_output(["git", "-C", str(path), *items], text=True).strip()

    try:
        return dict(commit=git("rev-parse", "HEAD"), dirty=bool(git("status", "--porcelain")))
    except (FileNotFoundError, subprocess.CalledProcessError):
        return None


class Batch:
    def __init__(self, options):
        self.native = options.native.resolve(strict=True)
        self.batch = uuid.uuid4().hex[:20]
        self.folder = options.output / self.batch
        self.raw = self.folder / "records"
        self.raw.mkdir(parents=True)
        self.rows = []
        self.twin = MuJoCo()
        self.design = design = DESIGNS[options.matrix]
        engines = ["mujoco", "physx"] if options.engines == "both" else [options.engines]
        self.metadata = dict(
            experiment="rail." + design.program.revision,
            world="simulation",
            batch=self.batch,
            framework=revision(ROOT),
            protocol=revision(ROOT / "protocol"),
            native_sha256=hashlib.sha256(self.native.read_bytes()).hexdigest(),
            python=platform.python_version(),
            host=platform.system() + " " + platform.machine(),
            twin_mujoco=self.twin.version,
            engines=engines,
            calibration=dict(engine="mujoco", drag=45, checks=CHECK_DRAG, seed=None)
            if design.calibrate
            else None,
            matrix=options.matrix,
            steps_ns=design.steps,
            seeds=design.seeds,
            cases=design.names,
            binding=BINDING | {"revision": design.program.revision},
            clock="simulation.ns",
            tick_ns=TICK_NS,
            deadline_ns=DEADLINE_NS,
            sources=CHANNELS,
            channels=["encoder", "station", "tool_rate", "load_rate"],
            programs_um=design.program.steps,
            drag_bank=HYPOTHESES,
            extra_drag=() if design.calibrate else EXTRA_DRAG,
            fit_limit_um=FIT_LIMIT_UM,
            warning_um=WARNING_UM,
            station_um=STATION_UM,
            position_um=POSITION_LIMIT,
            dwell_samples=DWELL,
            speed_um_s=SPEED_LIMIT,
            lag_um=LAG_LIMIT,
            peak_um_s=PEAK_LIMIT,
            complete=False,
        )
        self.save()
        print(self.folder.resolve(), flush=True)

    def save(self):
        archive.save_json(self.folder / "manifest.json", self.metadata)

    def run_id(self):
        return f"{self.batch}.{len(self.rows) + 1:04d}"

    def trial(self, engine, world, setup, name, seed=None, advisor=plan):
        record = run(self.native, world, setup, peer=ScopedPeer(setup.run), advisor=advisor)
        record.update(engine=engine, case=name, seed=seed)
        archive.dump(record, self.raw / (setup.run + ".json.gz"))
        audit(record)
        self.rows.append(archive.summary(record))
        return record

    def calibrate(self):
        cold = plan()
        archive.save_json(self.folder / "cold.json", cold)
        initial = Program(cold["selected"])
        discovery = self.trial(
            "mujoco",
            self.twin,
            Experiment(self.run_id(), Fixture(drag=45), Sensors(0, 0), initial),
            "discovery",
        )
        learned = candidate(discovery)
        checks = [
            self.trial(
                "mujoco",
                self.twin,
                Experiment(
                    self.run_id(), Fixture(drag=d), Sensors(0, 0), initial, habit=learned
                ),
                "qualification",
            )
            for d in CHECK_DRAG
        ]
        card = retain(discovery, checks)
        archive.save_json(self.folder / "card.json", card)
        cached = restore(json.loads((self.folder / "card.json").read_text()))
        return initial, cached

    def execute(self):
        initial, cached = (
            self.calibrate() if self.design.calibrate else (self.design.program("gentle"), None)
        )
        prepared = len(self.rows)
        for engine in self.metadata["engines"]:
            worker = (
                PhysX(self.folder / "kit.log") if engine == "physx" else nullcontext(self.twin)
            )
            with worker as world:
                if engine == "physx":
                    self.metadata["physx"] = dict(
                        image=IMAGE, id=world.image_id, version=world.version
                    )
                    self.save()
                for step in self.metadata["steps_ns"]:
                    for seed in self.metadata["seeds"]:
                        for case in self.design.conditions(seed, step):
                            setup = case.experiment(self.run_id(), initial, cached)
                            self.trial(engine, world, setup, case.name, seed, case.advisor())
                    print(
                        engine,
                        step,
                        "ns",
                        len(self.rows) - prepared,
                        "evaluation runs",
                        flush=True,
                    )
        self.metadata.update(
            complete=True,
            runs=len(self.rows),
            events=sum(x["events"] for x in self.rows),
            writes=sum(x["writes"] for x in self.rows),
            false_accept=sum(x["false_accept"] for x in self.rows),
        )
        for name, rows in [("trials", self.rows), ("summary", archive.aggregate(self.rows))]:
            (self.folder / (name + ".csv")).write_text(archive.table(rows), encoding="utf-8")
        self.save()
        print(f"{len(self.rows)} total runs, {self.metadata['events']} paired events")
        if self.metadata["false_accept"]:
            raise RuntimeError("acceptance disagrees with the external score, see trials.csv")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engines", choices=["mujoco", "physx", "both"], default="mujoco")
    parser.add_argument("--matrix", choices=tuple(DESIGNS), default="smoke")
    parser.add_argument(
        "--native",
        type=Path,
        default=default_adapter(),
        help="replay executable (default: Cargo release build)",
    )
    parser.add_argument("--output", type=Path, default=Path("build/rail"))
    args = parser.parse_args()
    if not args.native.is_file():
        parser.error(
            f"missing {args.native}, run cargo build --manifest-path crates/Cargo.toml "
            "--target-dir target --locked --release -p weftlark-replay or pass --native"
        )
    Batch(args).execute()


if __name__ == "__main__":
    main()
