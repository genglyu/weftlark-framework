"""Replay the two recorded program reports separately from synthetic unit tests."""

import unittest

from examples.review_limits import fragment


class ProgramRecordTests(unittest.TestCase):
    def test_committed_step_review_matches_static_analysis(self):
        report = fragment()
        self.assertNotIn("<!--LIMITS-->", report)
        self.assertIn("[[1288,22],[1302,22]]", report)
        self.assertIn('"gained":85,"lost":56', report)
