"""Simulated client contract tests, with no external workspace or SDK required."""

import gc
import sys
import unittest
import weakref
from contextlib import nullcontext
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import mock

from examples.roboharness_probe import client_for
from tests.test_locking import SAMPLE
from weftlark.lock import Refusal, canonical
from weftlark.sim.roboharness import JointPosition, validate


class EvaluatorLifetime(unittest.TestCase):
    @unittest.skipUnless(sys.implementation.name == "cpython", "checks reference counting")
    def test_completed_server_releases_evaluator_before_cyclic_gc(self):
        sdk = SimpleNamespace(RobotClient=lambda **settings: nullcontext())
        sim = SimpleNamespace(write_perception_snapshot=None)
        with (
            mock.patch.dict(sys.modules, {"robot_sdk": sdk, "sim.base": sim}),
            TemporaryDirectory() as work,
        ):
            if gc.isenabled():
                self.addCleanup(gc.enable)
                gc.disable()
            ev = Source(1)
            ref = weakref.ref(ev)
            with client_for(Path(work), ev):
                self.assertIs(ref(), ev)
            del ev
            self.assertIsNone(ref())


class Source:
    def __init__(self, width):
        self.n = width
        self.spec = dict(
            benchmark="roboharness_dex_v1",
            controller="JOINT_POSITION",
            action_dim=width,
            action_names=[f"out.{i}" for i in range(width)],
            action_low=[-1] * width,
            action_high=[1] * width,
            max_steps=2,
            control_freq_hz=20,
            timestep_s=0.002,
            substeps=25,
        )
        self.pos = 0
        self.controls = [0] * width
        self.config = SAMPLE["binding"]["configure"] | dict(
            tick_ns="50000000",
            ttl_ns="100000000",
            mode="position",
            inputs=[dict(name="first", unit="um")],
            axes=[
                dict(name=name, unit="um", min=-200, max=200, max_step=100, initial=0)
                for name in self.spec["action_names"]
            ],
        )

    def connect(self):
        return JointPosition(self, self.config, approved_spec=canonical(self.spec))

    def get_robot_spec(self):
        return deepcopy(self.spec)

    def get_obs(self, *, capture, load_arrays):
        if capture or load_arrays:
            raise ValueError("unexpected_camera")
        return dict(
            step_index=self.pos,
            max_steps=2,
            done=self.pos == 2,
            proprio=dict(joint_pos={"first": -0.00001}, ctrl=self.controls),
        )

    def step(self, action, **kw):
        self.pos += 1
        self.controls = action
        return self.get_obs(**kw), self.pos == 2


class Harness(unittest.TestCase):
    def camera(self, frame):
        src = Source(2)
        src.spec["cameras"] = ["ceiling"]
        get = src.get_obs

        def observe(*, capture, load_arrays):
            self.assertTrue(capture and load_arrays)
            obs = get(capture=False, load_arrays=False)
            return obs | {"cameras": {"ceiling": frame} if frame else {}}

        src.get_obs = observe
        return src.connect()

    def test_one_rgb_and_joint_reading_per_sample(self):
        rgb = SimpleNamespace(shape=(480, 512, 3), dtype="uint8")
        client = self.camera(dict(rgb=rgb, resolution=[480, 512], depth="not for the policy"))
        with self.assertRaisesRegex(Refusal, "unknown_camera"):
            client.sense_rgb(0, "other")
        sample, pixels = client.sense_rgb(0, "ceiling")
        self.assertIs(pixels, rgb)
        self.assertEqual((sample.values, sample.sampled_ns), ((-10,), 0))
        with self.assertRaisesRegex(Refusal, "inactive_step"):
            client.sense(0)
        with self.assertRaisesRegex(Refusal, "inactive_step"):
            client.sense_rgb(0, "ceiling")

    def test_missing_or_invalid_camera_cannot_enable_write(self):
        for shape, dtype in (
            (None, "uint8"),
            ((480, 512, 3), "float32"),
            ((480, 512, 4), "uint8"),
            ((0, 512, 3), "uint8"),
            ((512, 480, 3), "uint8"),
        ):
            rgb = SimpleNamespace(shape=shape, dtype=dtype)
            client = self.camera(dict(rgb=rgb, resolution=[480, 512]))
            with self.assertRaisesRegex(Refusal, "invalid_image"):
                client.sense_rgb(0, "ceiling")
            with self.assertRaisesRegex(Refusal, "wrong_step"):
                client.apply((10, 10), 1)
        with self.assertRaisesRegex(Refusal, "missing_camera"):
            self.camera(None).sense_rgb(0, "ceiling")
        for bad in (None, "ceiling", ["ceiling", "ceiling"], [42]):
            src = Source(1)
            src.spec["cameras"] = bad
            with self.assertRaisesRegex(Refusal, "invalid_cameras"):
                src.connect()

    def test_sensors_are_distinct_from_commands(self):
        for n in (28, 52, 257):
            service = Source(n)
            adapter = service.connect()
            self.assertEqual(adapter.sense(0).values, (-10,))
            adapter.apply((10,) * n, 1)
            self.assertEqual(adapter.sense(50_000_000).values, (-10,))
            adapter.apply((20,) * n, 2)
            self.assertTrue(adapter.done)
            with self.assertRaisesRegex(Refusal, "inactive_step"):
                adapter.sense(100_000_000)

    def test_reject_missing_units_reordering_and_clock_conflict(self):
        src = Source(52)
        for patch, why in (
            (dict(action_names=src.spec["action_names"][::-1]), "wrong_axes"),
            (dict(action_low=[-1]), "missing_bounds"),
            (dict(substeps=24), "clock_mismatch"),
            (dict(action_low=[0] * 52), "outside_limits"),
        ):
            with self.assertRaisesRegex(Refusal, why):
                validate(src.config, src.spec | patch)
        src.config["axes"][0]["unit"] = "guess"
        with self.assertRaisesRegex(Refusal, "unknown_unit"):
            src.connect()

    def test_unapproved_spec_missing_measurement_and_replaced_episode(self):
        src = Source(28)
        with self.assertRaisesRegex(Refusal, "wrong_spec"):
            JointPosition(src, src.config, approved_spec=canonical(src.spec | {"max_steps": 3}))
        obs = src.get_obs(capture=False, load_arrays=False)
        client = src.connect()
        src.get_obs = lambda **kw: obs
        obs["proprio"].pop("joint_pos")
        with self.assertRaisesRegex(Refusal, "missing_joint"):
            client.sense(0)
        obs["step_index"] = 2
        with self.assertRaisesRegex(Refusal, "wrong_observation"):
            client.sense(0)

    def test_clipped_step_fails_closed(self):
        src = Source(1)
        client = src.connect()
        client.sense(0)
        step = src.step
        src.step = lambda action, **kw: step([0.0], **kw)
        with self.assertRaisesRegex(Refusal, "wrong_receipt"):
            client.apply((20,), 1)
        with self.assertRaisesRegex(Refusal, "wrong_step"):
            client.apply((20,), 1)
        self.assertEqual(src.pos, 1)

    def test_unknown_delivery_never_retried(self):
        src = Source(1)
        client = src.connect()
        client.sense(0)

        def missing(action, **kw):
            src.pos += 1
            raise TimeoutError()

        src.step = missing
        with self.assertRaises(TimeoutError):
            client.apply((10,), 1)
        with self.assertRaisesRegex(Refusal, "wrong_step"):
            client.apply((10,), 1)
        self.assertEqual(src.pos, 1)

    def test_drift_and_unrepresentable_actions(self):
        src = Source(1)
        client = src.connect()
        client.sense(0)
        with self.assertRaisesRegex(Refusal, "unrepresentable_target"):
            client.apply((1,), 1)
        self.assertEqual(src.pos, 0)
        client.apply((10,), 1)
        src.controls = [0.00003]
        with self.assertRaisesRegex(Refusal, "wrong_receipt"):
            client.sense(50_000_000)
