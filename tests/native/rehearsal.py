"""Two separate instances of an off-the-shelf engine. No Kit required."""

import gzip
import shutil
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path

from examples import check_rehearsal, remember_rail
from examples.rehearsal import Bench, inspect_forecasts
from weftlark.lock import Refusal, parse
from weftlark.sim.episode import Experiment
from weftlark.sim.evidence import Sensors
from weftlark.sim.forecast import simulate
from weftlark.sim.mechanics import Fixture, MuJoCo
from weftlark.sim.rehearsal import measurement_error
from weftlark.sim.skill import Program


class Rehearsal(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "report"

    def test_isolated_worlds(self):
        plant, model = MuJoCo(), MuJoCo()
        plant.reset(Fixture(drag=45))
        plant.advance(1600)
        before = (
            plant.data.time,
            plant.data.qpos.copy().tolist(),
            plant.data.qvel.copy().tolist(),
        )
        first = simulate(8, (), Program("normal"), backend=model)
        simulate(45, (), Program("gentle"), backend=model)
        self.assertEqual(first, simulate(8, (), Program("normal"), backend=model))
        self.assertIsNot(plant.data, model.data)
        self.assertEqual(
            before, (plant.data.time, plant.data.qpos.tolist(), plant.data.qvel.tolist())
        )
        with ExitStack() as stack:
            bench = Bench(self.folder, stack, NATIVE)
            with self.assertRaisesRegex(Refusal, "shared_state"):
                bench.trial(
                    plant,
                    plant,
                    Experiment("same", Fixture(), Sensors(0, 0), Program("normal")),
                )

    def test_model_excludes_other_adapters_and_freezes_the_launch(self):
        with ExitStack() as stack:
            bench = Bench(self.folder, stack, NATIVE)
            plant, model = MuJoCo(), MuJoCo()
            spec = parse(bench.artifacts(model, Program)["model"])
            self.assertEqual(set(spec["source"]), {"mechanics.py", "forecast.py"})
            record, _ = bench.trial(
                plant,
                model,
                Experiment("direct", Fixture(), Sensors(0, 0), Program("gentle")),
                plan=False,
            )
            binding = parse(bench.archive.read(record["pin"]))
            initial = parse(bench.archive.read(binding["artifacts"]["scenario"]))
            self.assertFalse(initial["plan"])
            self.assertEqual(initial["initial"], "gentle")
            self.assertFalse(record["batches"])

    def test_compare_only_realized_inputs(self):
        actual = [dict(command=j, readings=dict(encoder=2)) for j in (10, 10, 30)]
        self.assertEqual(measurement_error([(10, 1), (20, 2), (30, 2)], actual), (1, 1))
        self.assertEqual(measurement_error([(0, 2)], actual), (0, None))

    def test_replan_abstain_and_replay(self):
        with ExitStack() as stack:
            b = Bench(self.folder, stack, NATIVE)
            b.compare(MuJoCo(), MuJoCo())
            b.save()
            self.assertEqual(check_rehearsal.inspect(self.folder, NATIVE), (4, 9))
            h = parse(gzip.decompress(b.archive.read(b.rows[1]["evidence"])))
            self.assertEqual(h["decisions"][0]["estimated_drag"], 44)
            self.assertEqual(h["changes"][0]["program"], "gentle")
            self.assertEqual(h["changes"][0]["ask_ns"], 160_000_000)
            h["path"][0]["readings"]["encoder"] += 1
            with self.assertRaisesRegex(Refusal, "unobserved_input"):
                inspect_forecasts(b.archive, h["pin"], h)

    @unittest.skipUnless(shutil.which("git"), "Git view of local memory")
    def test_versioned_transition(self):
        report = remember_rail.evaluate(self.folder, NATIVE)
        self.assertEqual(report["card"]["transition"]["trigger_um"], 8580)
        self.assertEqual((report["before"]["queries"], report["after"]["queries"]), (8, 0))
        self.assertEqual((report["restart"]["queries"], report["restored"]["queries"]), (0, 1))
        self.assertEqual(check_rehearsal.inspect(self.folder, NATIVE), (38, 11))


if __name__ == "__main__":
    NATIVE = Path(sys.argv.pop(1)).resolve(strict=True)
    unittest.main()
