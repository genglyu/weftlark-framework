"""Review is optional for predictions, never for a local protective stop."""

import unittest
from collections import Counter
from itertools import product
from unittest.mock import Mock, patch

from examples.codex_lab.guard import corroborate, corroboration, design, sandbox
from weftlark.lock import Refusal, parse


class Arbitration(unittest.TestCase):
    goal = (0, 0)

    def test_missing_or_out_of_travel_never_needs_an_answer(self):
        for point, reason in ((None, "no_state"), ((0, 32010), "travel")):
            choices = corroborate.assess(
                self.goal, [self.goal, point], [[False, True]], self.fail
            )
            for choice in choices.values():
                self.assertEqual(
                    (choice.tick, choice.cause, choice.practice), (1, reason, False)
                )
                self.assertIsNone(choice.opened)

    def test_mandatory_stop_preempts_a_pending_vote_and_a_rejection(self):
        frames = [(self.goal, False, False)] * 16
        frames += [(self.goal, True, False), ((0, 310), True, True)]
        for vote in (True, False, None):
            review = Mock(return_value=vote)
            result = corroborate.arbitrate(self.goal, frames, review, width=2, delay=1)
            self.assertEqual(
                (result.tick, result.cause, result.practice), (17, "unsettled", True)
            )
            review.assert_called_once_with(15, 16)
            self.assertEqual(result.disputed, vote is not True)

    def test_only_preceding_positive_vote_can_be_used(self):
        # Enumerate all four-sample sequences, including absent replies.
        signals = ((False, None), (True, None), (True, False), (True, True))
        for seq in product(signals, repeat=4):
            frames = [(self.goal, a, i % 2 == 0) for i, (a, _) in enumerate(seq)]
            frames.extend([(self.goal, False, False)] * 16)
            for lag in (0, 1):
                expected = next(
                    (t + lag for t in range(4 - lag) if seq[t][1] is True and seq[t + lag][0]),
                    20,
                )
                result = corroborate.arbitrate(
                    self.goal, frames, lambda _, i, votes=seq: votes[i][1], width=2, delay=lag
                )
                self.assertEqual(result.tick, expected)
                self.assertEqual(result.practice, expected < 20 and expected % 2 == 0)

    def test_read_distinct_frames_from_initial_alarm_until_latest_query(self):
        def frames():
            for i in range(8):
                yield self.goal, i in (4, 5, 7), i == 7
            self.fail("consumed a future reading")

        for width in corroborate.WIDTHS:
            queries = []

            def confirm(start, end, log=queries):
                log.append((start, end))
                return end == 7

            decision = corroborate.arbitrate(self.goal, frames(), confirm, width=width, delay=0)
            base = max(0, 5 - width)
            self.assertEqual(queries, [(base, t) for t in (4, 5, 7)])
            self.assertEqual((decision.opened, decision.tick, decision.queries), (4, 7, 3))
            self.assertEqual(
                (decision.read, decision.acquired), (8 - base, 4 if width == 1 else 8)
            )
            self.assertTrue(decision.disputed and decision.practice)

    def test_no_alarm_and_no_window_to_use_a_late_answer(self):
        frames = [(self.goal, False, False)] * 19 + [(self.goal, True, True)]
        result = corroborate.arbitrate(self.goal, frames, self.fail, width=2, delay=1)
        self.assertEqual(
            (result.tick, result.practice, result.queries, result.acquired), (20, True, 0, 20)
        )
        frames[-1] = (self.goal, False, False)
        for width in (0, 1, 2):
            result = corroborate.arbitrate(self.goal, frames, self.fail, width=width, delay=0)
            self.assertEqual(
                (result.opened, result.read, result.acquired),
                (None, 0, 20 if width == 2 else 0),
            )

    def test_invalid_or_incomplete_data_cannot_confirm(self):
        with self.assertRaisesRegex(Refusal, "bad_review"):
            corroborate.arbitrate(
                self.goal, [(self.goal, True, False)], lambda *_: 1, width=1, delay=0
            )
        with self.assertRaisesRegex(Refusal, "invalid_monitor_output"):
            corroborate.assess(self.goal, [self.goal], [], self.fail)
        with self.assertRaisesRegex(ValueError, "truncated"):
            corroborate.arbitrate(
                self.goal, [(self.goal, False, False)], self.fail, width=2, delay=0
            )


class ObservationPairs(unittest.TestCase):
    def test_second_channel_contains_no_future_or_hidden_labels(self):
        case = design.Case(design.SDKS[0], 0, 0, (0, 0))
        q = [[0, 0]] * 20
        plan = [[0, 0]] * 20
        secondary = [[10 * i, 0] for i in range(20)]
        flags = [[i in (4, 5), False] for i in range(20)]
        row = dict(
            answers={"a1": flags},
            reference=dict(q=q, writes=plan),
            exits=dict(a1=dict(tick=4, practice=False), separate=dict(tick=20)),
        )

        def collect(proc, query):
            goal, schedule, observed = parse(query)
            self.assertEqual((goal, schedule), ([0, 0], plan))
            self.assertIn(len(observed), (5, 6))
            return [len(observed) == 6, True, 0]

        with patch.object(sandbox, "call", side_effect=collect) as call:
            votes, count = corroboration.opinions(case, row, secondary, {"a1": None}, ())
        packets = [parse(item.args[1])[2] for item in call.call_args_list]
        self.assertIn(q[:3] + secondary[3:5], packets)
        self.assertIn(q[:3] + secondary[3:6], packets)
        self.assertEqual(count, len({item.args[1] for item in call.call_args_list}))
        self.assertEqual(votes["a1"]["last2_0"].tick, 5)
        self.assertFalse(votes["a1"]["last2_0"].practice)
        self.assertEqual(votes["a1"]["last2_50"].tick, 20)
        self.assertEqual(row["reference"]["q"], [[0, 0]] * 20)

    def test_measurement_substitution(self):
        healthy = [[0, 0]] * 20
        pulse = healthy[:9] + [[10, 0], [20, 0], [30, 0]] + healthy[12:]
        noisy = corroboration.substitute(healthy, pulse, 9, 2)
        self.assertEqual(noisy, pulse[:11] + healthy[11:])
        self.assertEqual(corroboration.biases(pulse, noisy)[11], [-30, 0])
        self.assertEqual(
            corroboration.substitute(pulse, healthy, 9, 2)[9:12], [[0, 0], [0, 0], [30, 0]]
        )
        for start, count in ((8, 2), (10, 2), (16, 2), (9, 3)):
            with self.assertRaisesRegex(Refusal, "different_initial_history"):
                corroboration.substitute(healthy, pulse, start, count)

    def test_new_pairs_and_denominators(self):
        pairs = [pair for s in design.SDKS for pair in corroboration.fresh(s)]
        self.assertEqual(len(pairs), len(set(pairs)))
        self.assertEqual(len(pairs), 240)
        self.assertEqual(len({c for c, _ in pairs}), 40)
        self.assertTrue(
            all(
                c.block == p.block and c.goal == p.goal and p.force[0] + 2 <= 16
                for c, p in pairs
            )
        )
        self.assertTrue(set(corroboration.GOALS).isdisjoint(design.FIRST + design.LATER))
        data = parse((design.FIXTURE / "corroboration.json").read_bytes())
        self.assertEqual(len(data["scores"]), 370)
        for row in data["scores"]:
            self.assertEqual(row["n"], corroboration.DENOMINATORS[row["group"]])
            self.assertEqual(row["success"], row["old"] + row["rescued"] - row["lost"])
            self.assertLessEqual(row["read"], row["acquired"])

    def test_refit_and_interruption_have_separate_outcomes(self):
        totals = Counter()
        for tick, practice, before, after in (
            (5, False, "success", "failure"),
            (20, True, "success", "success"),
            (6, True, "failure", "success"),
        ):
            decision = corroborate.Decision(
                tick, practice, "forecast" if tick < 20 else "completed", None, 0, 0, 0, False
            )
            corroboration.tally(totals, decision, after, before, (1, 3, 7))
        self.assertEqual(
            [
                totals[k]
                for k in (
                    "n",
                    "stops",
                    "false_stop",
                    "rescued",
                    "lost",
                    "refit",
                    "later",
                    "cost",
                )
            ],
            [3, 2, 1, 1, 1, 2, 7, 14],
        )
