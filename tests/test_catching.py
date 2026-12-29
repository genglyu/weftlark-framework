"""Optical fallback and independent evidence checks with no simulator required."""

import unittest

from examples.catch.admission import assess
from examples.catch.judge import END, START, Witness, still
from examples.catch.policy import MS, STEP, Catch, Program
from weftlark.lock import canonical
from weftlark.sim.native import Action, Reading


class Catching(unittest.TestCase):
    def test_no_followup_perception_after_edge(self):
        c = Catch(Program(205, 100, 2))
        for i, gray in enumerate((20, 235, 20, 235, 235)):
            self.assertIsNone(c.step(i * STEP, Reading((gray,), i * STEP)))
        self.assertEqual((c.trigger, c.start), (8 * MS, 106 * MS))
        for t in range(10 * MS, c.start, STEP):
            self.assertIsNone(c.step(t, None))
        self.assertIsInstance(c.step(c.start, None), Action)
        self.assertEqual(c.step(c.start + 2 * STEP, None).reason, "late_trigger")

    def test_broken_sequence(self):
        c = Catch(Program(205, 100, 2))
        c.step(0, Reading((20,), 0))
        c.step(STEP, Reading((235,), STEP))
        self.assertEqual(c.step(2 * STEP, Reading((235,), STEP)).reason, "broken_sequence")
        self.assertEqual(c.sent, 0)

    def test_witness_detects_a_bounce(self):
        w = Witness()
        w.observe(0, (False, 0))
        for t in range(START, END + 1, STEP):
            w.observe(t, (True, 31000 if t != START else 31400))
        self.assertEqual(w.presence(STEP), "pass")
        self.assertEqual(w.grade(STEP), "fail")
        w.window.pop()
        self.assertEqual(w.grade(STEP), "unknown")

    def test_exit_is_independent_of_receipt(self):
        values = [-29000, -29000, 29000, 29000]
        poses = [(t, values.copy()) for t in (END - STEP, END, END + STEP)]
        self.assertTrue(still(poses, STEP))
        self.assertFalse(still(poses[:-1], STEP))
        poses[-1][1][2] += 10
        self.assertFalse(still(poses, STEP))

    def test_qualified_interval(self):
        rig = dict(height_mm=[240, 260], x_mm=[-2, 2], version="test")
        for height, expected in [
            ([241, 242], "pass"),
            ([260, 261], "unknown"),
            ([261, 262], "fail"),
            ([250, 249], "unknown"),
            ([250, True], "unknown"),
        ]:
            got = assess(canonical(rig), canonical(rig | {"height_mm": height}))
            self.assertEqual(got, expected)
        self.assertEqual(assess(canonical(rig), b"{}"), "unknown")
