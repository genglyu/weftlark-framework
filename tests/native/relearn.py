"""Local proposals must not inspect the current mass, labels or future goals."""

import unittest
from unittest.mock import patch

from examples.authoring import policy
from examples.codex_lab import relearn, small_move, versions, watch
from weftlark.lock import Refusal, canonical


class Monitoring(unittest.TestCase):
    def test_same_limited_view_distinguishes_alarm_levels(self):
        for value, names in [
            (0, set()),
            (150, {"projection"}),
            (200, {"motion", "projection"}),
            (310, {"original", "motion", "projection"}),
        ]:
            readings = [[0, 0]] * 19 + [[0, value]]
            alarms = relearn.triggers(readings, [0, 0])
            self.assertEqual({name for name, on in alarms.items() if on}, names)

    def test_rounding_margin_is_a_warning_at_exact_nominal_tolerance(self):
        readings = [[-300, 0]] * 18
        self.assertEqual(watch.expected(readings, [0, 0], 0), (20, None))
        self.assertEqual(watch.expected(readings, [0, 0], 1), (17, "position_margin"))


class VersionSelection(unittest.TestCase):
    def test_prediction_needs_the_full_prefix_and_the_actual_command_increments(self):
        commands = [[100, 100], [200, 200]] + [[100, 100]] * 4
        response = dict(u=[1000, -1000], q=[[100 * i, -100 * i] for i in range(1, 7)])
        values = [[x, x] for x in (10, 30, 40, 50, 60, 70)]
        self.assertTrue(small_move.consistent(response, values, commands))
        with self.assertRaisesRegex(Refusal, "incomplete_motion"):
            small_move.consistent(response, values[:-1], commands)
        values[5][1] += 10
        self.assertFalse(small_move.consistent(response, values, commands))

    def test_compare_signed_steps_without_using_mass_labels(self):
        prior = versions.signature([[0, 0], [100, 200], [300, 600]], [[1000, 1000]] * 2)
        fresh = versions.signature([[0, 0], [-200, 400], [-600, 1200]], [[-2000, 2000]] * 2)
        other = versions.signature([[0, 0], [100, 200], [300, 620]], [[1000, 1000]] * 2)
        models = dict(previous=prior, recent=other)
        self.assertIsNone(versions.select(models, fresh, 1))
        self.assertEqual(versions.select(models, fresh, 2), "previous")
        self.assertIsNone(versions.select(dict(recent=other), fresh, 2))

    def test_unusable_check_refuses_the_measurement(self):
        samples = [[0, 0], [10, 20], [20, 30]]
        for commands in ([[0, 1000]] * 2, [[1000, 1000], [1000, 2000]], [[1000, 1000]]):
            with self.assertRaisesRegex(Refusal, "invalid_check"):
                versions.signature(samples, commands)


class Practice(unittest.TestCase):
    @staticmethod
    def row(passed):
        return dict(
            scene=dict(fault="none"),
            commands=20,
            receipts=20,
            asks=[],
            result="success" if passed else "failure",
            grade=dict(error_um=60, speed_um_s=800),
        )

    def generate(self, source, inputs, approved):
        self.assertEqual([r["run"] for r in inputs], ["step0", "step1", "step2"])
        self.assertTrue(all(set(r) == {"run", "observations"} for r in inputs))
        return canonical(dict(tables=[policy.BASELINE, [[0, 0]] + policy.BASELINE[1:]]))

    def exercise(self, passed, qualified):
        logs = [dict(run="private-block", observations=[]) for _ in range(3)]
        with patch.object(relearn.package, "generate", self.generate):
            return relearn.refit(
                logs,
                lambda index, table: [self.row(passed)] * 3,
                lambda table: self.row(qualified),
            )

    def test_no_qualified_candidate(self):
        result = self.exercise(False, True)
        self.assertEqual(result["practice"], 6)
        self.assertFalse(result["checked"])
        self.assertIsNone(result["table"])

    def test_independent_rejection_overrides_practice(self):
        result = self.exercise(True, False)
        self.assertEqual(result["practice"], 3)
        self.assertTrue(result["checked"])
        self.assertIsNone(result["table"])

    def test_accept_first_margin_only_after_independent_check(self):
        result = self.exercise(True, True)
        self.assertEqual(result["practice"], 3)
        self.assertTrue(result["checked"])
        self.assertEqual(result["table"], policy.BASELINE)
