"""Check the archive adapter on small synthetic counterexamples, without a hand checkout."""

from copy import deepcopy
from unittest import TestCase

from examples.hand_sampling import confusion, paired, select, time_case, unique
from weftlark.lock import Refusal
from weftlark.sampling import check


class HandRecords(TestCase):
    def test_same_total_does_not_mean_no_regressions(self):
        rows = [
            dict(
                policy="fixed",
                seed=str(k),
                group="wind",
                substeps="1",
                frames="1",
                safe="1",
                turn=str(k),
                solo="1",
                stable="1",
                passed=str(k),
            )
            for k in (0, 1)
        ]
        left = select(rows, "fixed", 2)
        right = deepcopy(left)
        for r in right.values():
            r["turn"] = r["passed"] = str(1 - int(r["passed"]))
        outcome = paired(left, right)
        self.assertEqual((outcome["before"], outcome["after"]), (1, 1))
        self.assertEqual(
            (outcome["gains"], outcome["losses"], outcome["loss_seeds"]), (1, 1, [1])
        )
        right["0"]["substeps"] = "2"
        with self.assertRaisesRegex(Refusal, "unmatched_conditions"):
            paired(left, right)
        rows[1]["safe"] = "0"
        with self.assertRaisesRegex(Refusal, "wrong_score"):
            select(rows, "fixed", 2)
        with self.assertRaisesRegex(Refusal, "duplicate_case"):
            unique(rows[:1] * 2, "seed", 2)

    def test_online_and_retrospective_acceptance(self):
        self.assertEqual(
            confusion([(1, 0), (0, 1), (1, 1), (0, 0)]),
            dict(matched=1, missed=1, false_release=1, neither=1, protocol_outcome="unknown"),
        )

    def test_same_delay_can_have_different_values(self):
        self.assertEqual(check(time_case(350, 15, 6))["state"], "available")
        self.assertEqual(check(time_case(360, 15, 6))["reason"], "not_ready")
        self.assertEqual(check(time_case(360, 10, 7))["reason"], "effect_late")
        self.assertEqual(check(time_case(360, 10, 6))["state"], "available")
