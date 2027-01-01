"""Portable merge and deterministic industrial control, without a simulator."""

import itertools
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from examples.collective_bench import Axes
from weftlark.collective import CollectiveHistory, Conflict, Contribution, merge
from weftlark.industrial import SEQUENCE, cycle
from weftlark.lock import Archive, Refusal, canonical, digest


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


class Sharing(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        donor = Archive(Path(tmp.name) / "donor")
        self.receiver = Archive(Path(tmp.name) / "receiver")
        self.history = CollectiveHistory(
            donor,
            "unused",
            "unused",
            part="memory",
            snapshot=lambda: self.record["context"],
            subject="cart.one",
            world="simulation",
            domain=b"dock",
        )
        self.entries = {"gate": b"approach", "alias": b"approach", "recheck": b"probe"}
        self.record = {
            "context": {
                "adapter": donor.put(b"adapter"),
                "calibration": donor.put(b"calibration"),
            },
            "unit": {
                "local": donor.put(b"local"),
                "portable": {name: donor.put(data) for name, data in self.entries.items()},
            },
        }
        # Isolate disclosure from the separate selection and review gates.
        self.history.selected = lambda: self.record

    def stage(self, contribution):
        return contribution.stage(
            self.receiver,
            expected=digest(canonical(self.record)),
            relation="same",
            mapping=b"map",
        )

    def reject_before_write(self, entries, error):
        with patch.object(self.receiver, "put", wraps=self.receiver.put) as put:
            with self.assertRaisesRegex(Refusal, f"^{error}$"):
                self.stage(Contribution(canonical(self.record), entries))
            put.assert_not_called()
        self.assertEqual(list(self.receiver.root.iterdir()), [])

    def test_private_bytes_cannot_leave_or_enter_as_portable(self):
        for field in ("local", "adapter", "calibration"):
            private = field.encode()
            self.record["unit"]["portable"]["recheck"] = digest(private)
            with self.subTest(field=field, side="sender"):
                with self.assertRaisesRegex(Refusal, "^private_reference$"):
                    self.history.share()
            with self.subTest(field=field, side="receiver"):
                entries = self.entries | {"recheck": private}
                self.reject_before_write(entries, "private_reference")

    def test_bad_final_item_or_bad_duplicate_leaves_no_partial_objects(self):
        for slot in ("recheck", "alias", "gate"):
            with self.subTest(slot=slot):
                self.reject_before_write(self.entries | {slot: b"corrupt"}, "artifact_mismatch")

    def test_two_public_slots_can_share_one_object(self):
        donor = self.history.archive
        with patch.object(donor, "read", wraps=donor.read) as read:
            sent = self.history.share()
            self.assertEqual(read.call_count, 2)
        self.assertEqual(sent.entries, self.entries)
        with patch.object(self.receiver, "put", wraps=self.receiver.put) as put:
            staged = self.stage(sent)
            self.assertEqual(put.call_count, 4)  # Two objects, the origin and the mapping.
        self.assertEqual(self.receiver.read(staged["origin"]), canonical(self.record))
        self.assertEqual(self.receiver.read(staged["mapping"]), b"map")
        expected = {staged["origin"], staged["mapping"]}
        for data in self.entries.values():
            self.assertEqual(self.receiver.read(digest(data)), data)
            expected.add(digest(data))
        self.assertEqual({p.name for p in self.receiver.root.iterdir()}, expected)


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
