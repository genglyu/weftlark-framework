"""Portable merge and deterministic industrial control, without a simulator."""

import itertools
import unittest

from examples.collective_bench import Axes
from weftlark.collective import Conflict, merge
from weftlark.industrial import SEQUENCE, cycle
from weftlark.lock import Refusal, digest


class Portable(unittest.TestCase):
    def setUp(self):
        self.a, self.b, self.c, self.v, self.w = [digest(bytes([i])) for i in range(5)]

    def test_order_independent_add_edit_delete(self):
        old = {"turn": self.v, "retire": self.w}
        branches = {
            self.a: {"turn": self.w, "retire": self.w, "new": self.v},
            self.b: {"turn": self.v, "other": self.w},
            self.c: {"turn": self.w, "new": self.v},
        }
        for order in itertools.permutations(branches.items()):
            self.assertEqual(
                merge(old, dict(order)),
                {"turn": self.w, "new": self.v, "other": self.w},
            )

    def test_delete_against_edit_requires_a_changed_branch(self):
        old = {"reach": self.v}
        branches = {self.a: {}, self.b: {"reach": self.w}, self.c: old}
        for invalid in ({}, {"reach": self.c}, {"reach": self.v}):
            with self.assertRaises(Conflict) as error:
                merge(old, branches, resolve=invalid)
            self.assertEqual(error.exception.choices, {"reach": {self.a: None, self.b: self.w}})
        self.assertEqual(merge(old, branches, resolve={"reach": self.a}), {})
        self.assertEqual(merge(old, branches, resolve={"reach": self.b}), branches[self.b])
        with self.assertRaisesRegex(Refusal, "wrong_merge"):
            merge(old, branches, resolve={"reach": self.a, "stray": self.b})

    def test_unchanged_and_duplicated_edits(self):
        old = {"turn": self.v}
        self.assertEqual(merge(old, {self.a: old, self.b: old}), old)
        self.assertEqual(merge(old, {self.a: {}, self.b: {}}), {})
        with self.assertRaisesRegex(Refusal, "wrong_method"):
            merge(old, {self.a: old})
        with self.assertRaisesRegex(Refusal, "invalid_collective"):
            merge(old, {self.a: old, self.b: {"turn": 42}})

    def test_mirror_coordinates_are_invertible(self):
        target = Axes((1, 0), (1, -1), (-3, 2))
        for x in ([0, 0], [-5, 19], [20, -14]):
            self.assertEqual(target.decode(target.encode(x)), x)
        for order, signs in [((1, 1), (1, -1)), ((1, 0), (0, 1))]:
            with self.assertRaises(ValueError):
                Axes(order, signs, (-3, 2))


class IndustrialTree(unittest.TestCase):
    def test_fixed_sequence_and_no_acceleration(self):
        log = []

        def yes(name):
            log.append(name)
            return True

        for _ in range(3):
            self.assertEqual(cycle(yes, yes, self.fail)["status"], "complete")
        expected = [
            "order",
            "authorized",
            "fresh",
            "reserved",
            "interlocked",
            "observe",
            "propose",
            "authorized",
            "fresh",
            "reserved",
            "interlocked",
            "commit",
            "acknowledged",
            "effect",
            "verified",
            "clearance",
        ]
        self.assertEqual(log, expected * 3)

    def test_stop_at_every_unconfirmed_leaf(self):
        for index, name in enumerate(SEQUENCE):
            for value in (False, None, 1, "unknown"):
                with self.subTest(at=index, value=value):
                    seen, holds = [], []

                    def step(node, seen=seen, value=value, index=index):
                        seen.append(node)
                        return value if len(seen) == index + 1 else True

                    outcome = cycle(step, step, holds.append)
                    self.assertEqual(outcome["status"], "held")
                    self.assertEqual(holds, [name])
                    self.assertEqual(seen, list(SEQUENCE[: index + 1]))
                    if index < SEQUENCE.index("commit"):
                        self.assertNotIn("commit", seen)
                    if index < SEQUENCE.index("clearance"):
                        self.assertNotIn("clearance", seen)

    def test_exception_at_each_leaf_retains_and_propagates(self):
        for index, name in enumerate(SEQUENCE):
            with self.subTest(at=index):
                seen, held = [], []

                def step(node, seen=seen, index=index):
                    seen.append(node)
                    if len(seen) == index + 1:
                        raise TimeoutError()
                    return True

                with self.assertRaises(TimeoutError):
                    cycle(step, step, held.append)
                self.assertEqual(held, [name])
                self.assertEqual(seen, list(SEQUENCE[: index + 1]))

    def test_no_retry_on_unknown_write(self):
        calls = []
        held = []

        def action(name):
            calls.append(name)
            if name == "commit":
                raise TimeoutError()
            return True

        with self.assertRaises(TimeoutError):
            cycle(lambda _: True, action, held.append)
        self.assertEqual(calls, ["observe", "propose", "commit"])
        self.assertEqual(held, ["commit"])
