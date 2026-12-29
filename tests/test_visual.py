"""No renderer needed for frame, proposal and score semantics."""

import unittest

from examples.visual import arm, exchange
from weftlark.lock import canonical


class Visual(unittest.TestCase):
    def setUp(self):
        self.view = exchange.expose("a" * 64, 0, arm.INITIAL, b"image")
        self.valid = dict(frame=self.view["frame"], delta_mrad=[340, 160], finish=False)

    def resolve(self, message):
        return exchange.resolve(
            message, self.view["frame"], arm.INITIAL, elapsed_ns=0, timeout_ns=1
        )

    def test_timeout_is_exclusive_even_when_the_image_is_still_current(self):
        for elapsed in (-1, 1000, 1001):
            with self.assertRaisesRegex(ValueError, "no_reply"):
                exchange.resolve(
                    canonical(self.valid),
                    self.view["frame"],
                    arm.INITIAL,
                    elapsed_ns=elapsed,
                    timeout_ns=1000,
                )

    def test_snapshot_binds_image_tick_command_and_run(self):
        self.assertEqual(self.resolve(canonical(self.valid)), ((-110, 1310), False))
        for pin, i, pos, data in (
            ("b" * 64, 0, arm.INITIAL, b"image"),
            ("a" * 64, 1, arm.INITIAL, b"image"),
            ("a" * 64, 0, (0, 0), b"image"),
            ("a" * 64, 0, arm.INITIAL, b"other"),
        ):
            wrong = exchange.expose(pin, i, pos, data)
            with self.assertRaisesRegex(ValueError, "wrong_frame"):
                exchange.resolve(
                    canonical(self.valid), wrong["frame"], pos, elapsed_ns=0, timeout_ns=1
                )

    def test_non_numeric_extra_command_and_abstention(self):
        for delta in ([], [1], [1, 2, 3], [2, True], ["0", 3], [0.4, 10], [351, 0], [-352, 3]):
            with self.assertRaisesRegex(ValueError, "invalid_delta"):
                self.resolve(canonical(self.valid | dict(delta_mrad=delta)))
        with self.assertRaisesRegex(ValueError, "range"):
            exchange.resolve(
                canonical(self.valid),
                self.view["frame"],
                (1700, 200),
                elapsed_ns=0,
                timeout_ns=1,
            )
        with self.assertRaisesRegex(ValueError, "observe_again"):
            self.resolve(canonical(self.valid | dict(delta_mrad=None)))
        raw = canonical(self.valid)
        for message in (
            raw + raw,
            b"x" * 1025,
            b"",
            b"\xff",
            b'{"a":1,"a":2}',
            b"null",
            canonical(self.valid | dict(next=[0, 0])),
            canonical(self.valid | dict(finish=1)),
        ):
            with self.assertRaisesRegex(ValueError, "invalid_reply"):
                self.resolve(message)

    def test_settle_needs_two_post_move_samples_and_complete_evidence(self):
        ok = dict(error_mm=9.0, speed_rad_s=0.04)
        for count in range(4):
            self.assertEqual(arm.score([ok] * count, completed=True, moved=True), "unknown")
        self.assertEqual(arm.score([ok] * 4, completed=False, moved=True), "unknown")
        self.assertEqual(arm.score([ok] * 4, completed=True, moved=True), "pass")
        for miss in (dict(error_mm=9.001), dict(speed_rad_s=0.041)):
            self.assertEqual(
                arm.score([ok, ok, ok | miss, ok], completed=True, moved=True), "fail"
            )
