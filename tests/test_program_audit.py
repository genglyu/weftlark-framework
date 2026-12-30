"""Synthetic checks for the static audit. No external policies or archive needed."""

import tempfile
import unittest
from pathlib import Path

from examples.program_audit import AXES, POSES, compare, extract, pinned, recount, schedule
from examples.review_limits import fragment
from examples.schedule_check import edge, threshold
from protocol.conformance import valid_input


class ProgramAuditTests(unittest.TestCase):
    def test_committed_step_review_matches_static_analysis(self):
        report = fragment()
        self.assertNotIn("<!--LIMITS-->", report)
        self.assertIn("[[1288,22],[1302,22]]", report)
        self.assertIn('"gained":85,"lost":56', report)

    def test_minimum_uniform_step_includes_equal_edges_and_all_ties(self):
        self.assertEqual(threshold([1288, 0], [-14, -1302]), (1302, [1, 2]))
        self.assertEqual(threshold([7], [7]), (1, [1]))
        self.assertEqual(edge([0], [14], "one", 13)[0]["axes"][0]["max_step"], 13)
        with self.assertRaises(ValueError):
            threshold([0], [0, 1])

    def test_synthetic_edge_uses_the_core_protocol(self):
        case = edge([0] * AXES, [0] * (AXES - 1) + [1302], "fixture")
        self.assertTrue(all(map(valid_input, case)))
        self.assertEqual(len(case[0]["axes"]), AXES)
        self.assertEqual(case[-1]["op"], "commit")

    def test_phase_and_wrap_edge(self):
        # Every forward edge is 14 mrad, the wrap is seven times larger.
        poses = [[0] * (AXES - 1) + [i * 14] for i in range(POSES)]
        check = schedule(poses)
        self.assertEqual(check["checks"], 48**2)
        self.assertEqual(check["distinct_start_schedules"], 48)
        self.assertEqual(check["max_cyclic_step_mrad"], 98)
        self.assertEqual(check["cycle_ms"], 960)
        with self.assertRaises(ValueError):
            schedule(poses[:-1])

    def test_static_data_only_and_pin(self):
        data = "x" * (POSES * AXES)
        first, table = extract(f"raise ValueError('{data}')")
        second, other = extract(f"raise ValueError('y{data[1:]}')")
        self.assertEqual(first, second)
        self.assertEqual(other[0][0] - table[0][0], 14)
        self.assertEqual(table[1:], other[1:])
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "365b.py"
            path.write_text(data)
            with self.assertRaises(ValueError):
                pinned(path)

    def test_upgrades_have_two_directions(self):
        counts = compare([(0, 1), (0, 1), (1, 0), (0, 0)])
        self.assertEqual((counts["gained"], counts["lost"], counts["net"]), (2, 1, 1))
        self.assertEqual(compare([(1, 1)])["exact_two_sided_p"], 1)
        row = dict(suite="a", seed="2", base_pass="1", thick_pass="1", adjusted_pass="0")
        self.assertEqual(recount([row], {"a": (2, 1)})["a"]["retuning"]["lost"], 1)
        for rows in ([row, row], [row], [row, dict(row, seed="3", base_pass="-1")]):
            with self.assertRaises(ValueError):
                recount(rows, {"a": (2, 2)})
