"""Small physical regression and deliberate post-run inconsistencies."""

import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from shutil import copyfile
from unittest.mock import patch

from examples.peripherals import audit, controls, drivers, matrix, review_controls, study
from examples.peripherals.hardware import ARRAY, DEPTH, SWITCH, Module, Plant
from weftlark.lock import Archive, Refusal, canonical, parse


class ApplicationInventory(unittest.TestCase):
    def test_only_the_unchanged_timing_study_can_accompany_the_original_application(self):
        source = matrix.BASE
        timing = "examples/catch/reaction.py"
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            docs = root / "docs/validation/peripherals"
            docs.mkdir(parents=True)
            copyfile(matrix.DOC / "application.json", docs / "application.json")
            original = parse((docs / "application.json").read_bytes())
            self.assertEqual(len(original), 13)
            self.assertNotIn(timing, original)
            for name in original:
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                copyfile(source / name, root / name)

            program = root / "docs/validation/catch/program.json"
            with patch.multiple(matrix, BASE=root, DOC=docs, PROGRAM=program):
                self.assertEqual(matrix.unchanged(), original)
                script = root / timing
                copyfile(source / timing, script)
                self.assertEqual(matrix.unchanged(), original)

                extra = script.with_name("extra.py")
                copyfile(script, extra)
                with self.assertRaisesRegex(Refusal, "^application_inventory$"):
                    matrix.unchanged()
                extra.unlink()
                script.write_bytes(script.read_bytes() + b"\n")
                with self.assertRaisesRegex(Refusal, "^timing_study_changed$"):
                    matrix.unchanged()
                copyfile(source / timing, script)
                program.write_bytes(program.read_bytes() + b"\n")
                with self.assertRaisesRegex(Refusal, "^application_changed$"):
                    matrix.unchanged()


class Peripherals(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.folder = Path(temp.name)
        cls.archive = a = Archive(cls.folder / "objects")
        release, program = study.publish(a)
        cls.rows = {
            route: study.execute(
                a,
                controls.SCENE,
                route,
                0 if route == "original" else matrix.SEEDS[0],
                release,
                program,
                "smoke." + route,
            )
            for route in matrix.ROUTES
        }
        cls.rows = parse(canonical(cls.rows))
        cls.challenges = parse(canonical(controls.run(a, release)))
        (cls.folder / "study.json").write_bytes(b"{}")

    def review(self):
        return audit.Review(self.folder)

    def test_offline_replay_of_actual_devices_and_losses(self):
        reviewer = self.review()
        fingerprints = {reviewer.episode(row, k) for k, row in self.rows.items()}
        self.assertEqual(len(fingerprints), 1)
        self.assertEqual(self.rows["original"]["row"]["grade"], "success")
        review_controls.controls(reviewer, self.challenges)
        self.assertEqual(len(reviewer.requests), 1)
        self.assertEqual(len(reviewer.goals), 1)

    def test_wrong_channel_or_command_even_with_new_content_digest(self):
        for what in ("channel", "setpoint", "sample"):
            with self.subTest(what=what):
                row = deepcopy(self.rows["converted"])
                data = parse(self.archive.read(row["telemetry"]))
                if what == "channel":
                    data["reads"][0][2][0] += 1
                elif what == "setpoint":
                    data["writes"][0][-1][0] += 1
                else:
                    data["reads"][0][3][1] = 0.18
                    data["reads"][0][4][1] = 180000
                row["telemetry"] = self.archive.put(canonical(data))
                with self.assertRaises(Refusal):
                    self.review().episode(row, "converted")

    def test_wrong_evidence_and_premature_exit(self):
        for what in ("accept", "endpoint", "proof"):
            with self.subTest(what=what):
                data = deepcopy(self.challenges)
                if what == "accept":
                    data["drops"][0]["status"][2] = "success"
                elif what == "endpoint":
                    data["admission"]["fastest"]["result"]["plan"]["steps"][-1]["provider"] = (
                        "bus.71"
                    )
                else:
                    data["drops"][0]["events"].insert(
                        -1, dict(op="exit", pin=data["drops"][0]["pin"])
                    )
                with self.assertRaises(Refusal):
                    review_controls.controls(self.review(), data)

    def test_register_changes_and_noncontiguous_views(self):
        plant = Plant(controls.SCENE, [Module(ARRAY, 12), Module(DEPTH, 4), Module(SWITCH, 5)])
        m = plant.model
        # Inspect actual disjoint slices. Intervening rows of an unrelated
        # device must not invalidate the selected endpoint.
        views = list(drivers._watch((m.sensor_user,), [0, 2]))
        m.sensor_user[1, 0] += 1
        self.assertTrue(all(view.tobytes() == before for view, before in views))
        m.sensor_user[1, 0] -= 1
        m.sensor_user[2, 0] += 1
        self.assertFalse(all(view.tobytes() == before for view, before in views))
        m.sensor_user[2, 0] -= 1
        devices, ignored = drivers.scan(plant)
        self.assertEqual(ignored, [])
        array, depth, switch = devices
        m.site_pos[array.sites[-1], 2] += 0.001
        self.assertFalse(array.live())
        self.assertTrue(depth.live())
        m.sensor_delay[depth.rows[0]] = 0.001
        self.assertFalse(depth.live())
        self.assertTrue(switch.live())
        m.sensor_user[switch.rows[0], 1] = 0
        self.assertFalse(switch.live())


if __name__ == "__main__":
    unittest.main()
