"""No paid calls. Exercise real physics and the Rust gate under a synthetic clock."""

import subprocess
import unittest
from concurrent.futures import Future
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from examples.codex_lab import camera, interrupt, live_audit, package, physics, slides, stopping
from weftlark import codex
from weftlark.lock import Refusal, canonical, digest, parse


class InlineWorker:
    """Resolve a future deterministically before the next simulated tick."""

    def __init__(self, max_workers):
        self.workers = max_workers

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def submit(self, fn):
        future = Future()
        try:
            future.set_result(fn())
        except Exception as exc:
            future.set_exception(exc)
        return future


class Clock:
    def __init__(self):
        self.now = 0

    def sleep(self, seconds):
        self.now += round(seconds * 1e9)

    def read(self):
        return self.now


class Interrupts(unittest.TestCase):
    def simulate(self, advice):
        ticks = Clock()
        calls = []

        def respond(job):
            calls.append(job.ticket)
            if isinstance(advice, Exception):
                raise advice
            job._response = codex.Response(
                job.ticket, canonical(dict(mapping=advice)), 1, {}, ("stand-in",)
            )
            return job._response

        with (
            TemporaryDirectory() as temp,
            patch.object(interrupt, "ThreadPoolExecutor", InlineWorker),
            patch.object(interrupt.time, "monotonic_ns", ticks.read),
            patch.object(interrupt.time, "sleep", ticks.sleep),
            patch.object(codex.Request, "invoke", respond),
        ):
            row = interrupt.trial(Path(temp) / "run", 1)
        self.assertEqual(calls, [row["ticket"]])
        self.assertEqual(row["ask"], [1])
        return row

    def stopped(self, row):
        self.assertEqual(row["resume"], [])
        self.assertEqual(row["writes"], [0])
        self.assertEqual(row["cause"], "help_expired")
        self.assertEqual(row["outcome"], "unknown")
        self.assertEqual(row["ticks"], 5)

    def test_unavailable_or_bad_advisor_never_delays_exit(self):
        cases = [
            (FileNotFoundError("private host path"), "advisor_error"),
            (subprocess.TimeoutExpired("client", 2), "advisor_error"),
            (ValueError("untrusted stderr"), "advisor_error"),
            ("unclear", "abstained"),
            ("unrecognized", "invalid_mapping"),
        ]
        for value, expected in cases:
            with self.subTest(expected=expected):
                row = self.simulate(value)
                self.stopped(row)
                self.assertEqual(row["advise"], [])
                self.assertEqual(row["gate"], expected)
                if isinstance(value, Exception):
                    self.assertIsNone(row["mapping"])
                    self.assertNotIn(str(value), str(row))

    def test_plausible_wrong_sign_is_vetoed_after_fresh_observation(self):
        row = self.simulate("positive")
        self.assertEqual(row["advise"], [2])
        self.stopped(row)

    def test_missing_markers_never_generate_a_calibration_question(self):
        ticks = Clock()
        with (
            TemporaryDirectory() as temp,
            patch.object(interrupt.time, "monotonic_ns", ticks.read),
            patch.object(interrupt.time, "sleep", ticks.sleep),
            patch("examples.attention.feedback.pose", return_value=None),
            patch.object(codex.Request, "invoke") as send,
        ):
            row = interrupt.trial(Path(temp) / "unresolved", 1)
        send.assert_not_called()
        self.assertEqual(row["gate"], "unsupported_observation")
        self.assertEqual(row["requests"], ["unresolved_markers"])
        self.assertEqual(row["writes"], [])
        self.assertEqual(row["ticks"], 4)
        self.assertEqual(row["cause"], "help_expired")
        self.assertEqual(row["outcome"], "unknown")

    def test_confirmed_sign_requires_new_frame_and_separate_write(self):
        row = self.simulate("negative")
        self.assertEqual(row["advise"], [2])
        self.assertEqual(row["resume"], [3])
        self.assertEqual(row["writes"], [0, *range(4, 13)])
        self.assertEqual(row["outcome"], "success")

    def test_replay_rejects_false_recovery_and_different_frame(self):
        short, long = parse(live_audit.RECORD.read_bytes())
        with self.assertRaisesRegex(Refusal, "wrong_order"):
            live_audit.check([short | dict(resume=[5]), long])
        with self.assertRaisesRegex(Refusal, "different_inputs"):
            live_audit.check([short, long | dict(frames=[])])


class Delivery(unittest.TestCase):
    def test_tools_and_hypotheses_are_different_deliveries(self):
        tool = package.reviewed()
        with self.assertRaisesRegex(Refusal, "invalid_camera_advice"):
            camera.validate(tool)
        with self.assertRaisesRegex(Refusal, "invalid_mapping"):
            interrupt.validate({"mapping": "negative", "ctrl": [0]})
        with self.assertRaisesRegex(Refusal, "invalid_tool"):
            slides.validate(tool | {"source": ""})
        with patch("subprocess.run", side_effect=AssertionError("executed unreviewed bytes")):
            with self.assertRaisesRegex(Refusal, "unreviewed_source"):
                package.generate(tool["source"].encode() + b" ", [], package.REVIEWED)

    def test_local_manifest_cannot_replace_trusted_offer(self):
        with TemporaryDirectory() as temp:
            room = Path(temp)
            (room / "TASK.md").write_bytes(b"synthetic")
            files = [
                "AGENTS.md",
                "deliver.py",
                "robot_config/config.json",
                *[f"perception/step{i}.json" for i in range(3)],
            ]
            for f in files:
                (room / f).parent.mkdir(exist_ok=True)
                (room / f).write_bytes(b"{}")
            manifest = canonical(
                dict(
                    inputs=digest(canonical({f: digest(b"{}") for f in files})),
                    format="slide.ratios.v1",
                    brief=digest(b"synthetic"),
                )
            )
            (room / "offer.json").write_bytes(manifest)
            job, context = slides.request(room, expected=digest(manifest))
            self.assertEqual(job.context, digest(context))
            (room / "perception/step2.json").write_bytes(b"[]")
            with self.assertRaisesRegex(Refusal, "changed_inputs"):
                slides.request(room, expected=digest(manifest))
            (room / "offer.json").write_bytes(manifest + b"\n")
            with self.assertRaisesRegex(Refusal, "wrong_offer"):
                slides.request(room, expected=digest(manifest))


class Practice(unittest.TestCase):
    def test_stopping_requires_only_the_consumed_prefix(self):
        def scores():
            yield None
            yield (0.55, 0, 1)
            yield (0.25, 0, 2)
            raise AssertionError("future practice leaked into the decision")

        self.assertEqual(stopping.stop(scores(), 12, 1.0), dict(tried=2, choice=1))
        self.assertEqual(stopping.stop(scores(), 12, 0.25), dict(tried=3, choice=2))
        self.assertEqual(stopping.stop(scores(), 2, 0.25), dict(tried=2, choice=1))
        self.assertEqual(stopping.stop(scores(), 1, None), dict(tried=1, choice=None))
        self.assertEqual(stopping.stop(iter([None]), 12, None), dict(tried=1, choice=None))

    def test_motion_without_drive_is_rejected(self):
        row = dict(
            sdk="SharpaWave",
            scene=dict(goal=[6000, 10000], load=1000, fault="unpowered"),
            commands=1,
            receipts=1,
            grade=dict(target="unknown", constraints="unknown", history="unknown"),
        )
        truth = [[[0, 0], [0, 0]]]
        trace = dict(log=[dict(op="commit", values=[6000, 10000])], truth=truth)
        self.assertEqual(physics.integrate(row, trace), 0)
        truth[0][1][0] = 1.0
        with self.assertRaisesRegex(Refusal, "dynamics_mismatch"):
            physics.integrate(row, trace)
