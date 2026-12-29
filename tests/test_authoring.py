"""Domain validation is separate from a valid Authoring 1 manifest."""

import unittest
from copy import deepcopy

from examples.authoring import calibration, judge, plan, policy, reopen
from weftlark.lock import Refusal, canonical
from weftlark.sim.native import Action, Attention, Reading


class LocalPlayer(unittest.TestCase):
    def test_data_only_with_bounded_practice(self):
        base = policy.BASELINE
        valid = canonical({"tables": [base]})
        self.assertEqual(policy.candidates(valid, budget=1), [base])
        for payload, message in (
            ({"tables": [base], "approve": True}, "invalid_payload"),
            ({"tables": [base], "judge": "new"}, "invalid_payload"),
            ({"tables": ["run something"]}, "invalid_motion"),
            ({"tables": []}, "practice_budget"),
            ({"tables": [base] * 4}, "practice_budget"),
            ({"tables": [base, base]}, "duplicate_motion"),
            ({"tables": [base[:-1]]}, "invalid_motion"),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(Refusal, message):
                policy.candidates(canonical(payload), budget=3)
        for idx, pair in (
            (0, [True, 0]),
            (0, [-1, 0]),
            (0, [1201, 0]),
            (1, [50]),
            (-1, [999, 1000]),
        ):
            table = deepcopy(base)
            table[idx] = pair
            with self.assertRaisesRegex(Refusal, "invalid_motion"):
                policy.candidates(canonical({"tables": [table]}), budget=1)

    def test_signed_displacements_and_no_action_without_observation(self):
        goal = [-12000, 7000]
        play = policy.player(canonical(policy.BASELINE), goal)
        self.assertIsInstance(play(0, None), Attention)
        self.assertEqual(play(0, Reading((33000, 0), 0)).reason, "travel")
        self.assertEqual(play(0, Reading((0, 0), 0)), Action(tuple(goal), 2 * policy.TICK))
        now = (policy.STEPS - 1) * policy.TICK
        self.assertEqual(play(now, Reading((0, 0), now)).reason, "unsettled")
        with self.assertRaisesRegex(Refusal, "goal_range"):
            policy.player(canonical(policy.BASELINE), [policy.TARGET_LIMIT + 1, 0])

    def test_missing_final_sample_and_fast_motion_cannot_pass(self):
        target = [7000, 9000]
        samples = [(target, (0, 0))] * policy.STEPS
        self.assertEqual(judge.grade(samples, target)["target"], "pass")
        self.assertEqual(judge.grade(samples[:-1], target)["target"], "unknown")
        samples[-1] = (target, (judge.SPEED + 1, 0))
        self.assertEqual(judge.grade(samples, target)["target"], "fail")
        samples[2] = ((policy.TRAVEL + 1, 0), (0, 0))
        self.assertEqual(judge.grade(samples, target)["constraints"], "fail")

    def test_no_carryover_from_calibration_to_reassessment(self):
        test = [
            plan.scene(load + delta, *goal)
            for load in calibration.LOADS
            for delta in (-20, 20)
            for goal in calibration.GOALS
        ]
        self.assertTrue(all(s not in test for s in reopen.TESTS + reopen.PROBES))
        self.assertTrue(all(s not in reopen.TESTS for s in reopen.PROBES))
        self.assertEqual(len(test), 64)
        self.assertEqual(len(reopen.TESTS), 26)

    def test_no_eligible_table_means_no_choice(self):
        good = dict(target="pass", history="pass", constraints="pass", error_um=5, speed_um_s=1)
        bad = good | {"target": "fail"}
        unknown = good | {"history": "unknown"}
        self.assertIsNone(calibration.choose([unknown, bad]))
        self.assertEqual(calibration.choose([bad, good, unknown]), 1)
        self.assertEqual(calibration.choose([good, good | {"error_um": 3}]), 1)
