"""Trusted simulator loop and Python extension. Run after tools/build_sim.sh."""

import tempfile
import unittest

import _weftlark

from tests.test_locking import SAMPLE
from weftlark.lock import BEHAVIOR, ENVIRONMENT, OPTIONAL, Archive, canonical
from weftlark.sim.native import Action, Assessment, Attention, MuJoCo, Reading, Run


class Simulation(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.a = Archive(root.name)
        self.writes = []
        self.stops = []
        self.log = []
        self.parts = {k: None if k in OPTIONAL else k.encode() for k in BEHAVIOR}
        self.env = {k: k.encode() for k in ENVIRONMENT}
        self.loaded = self.parts | self.env
        self.config = SAMPLE["binding"]["configure"]

    def install(self, n=1, world="simulation"):
        axes = [self.config["axes"][0] | {"name": "long." * 16 + str(i)} for i in range(n)]
        c = self.config | {"axes": axes}
        r = self.a.publish(c, self.parts)
        return self.a.prepare(r, c, self.env, world=world, run=self.id())

    def new(self, n=1, **extra):
        defaults = dict(
            task="check",
            goal="target",
            generation=7,
            deadline_ns=120,
            lower=[-50] * n,
            upper=[50] * n,
            sense=lambda now: Reading((0,), now),
            decide=lambda now, reading: Action((10,) * n, now + 8),
            apply=lambda values, seq: self.writes.append((values, seq)) is None,
            barrier=self.stops.append,
            audit=self.log.append,
        )
        return Run(self.a, self.install(n), self.loaded, **(defaults | extra))

    def test_simulated_only_and_installed_bytes(self):
        pin = self.install(world="physical")
        record = self.a.inspect(pin, self.loaded)
        with self.assertRaisesRegex(ValueError, "wrong_world"):
            _weftlark.Simulation(canonical(record), "test", 7, "goal")
        record["installed"]["runtime"] = "f" * 64
        with self.assertRaisesRegex(ValueError, "artifact_mismatch"):
            _weftlark.Simulation(canonical(record), "test", 7, "goal")

    def test_arbitrary_width_receipts_and_independent_evidence(self):
        driver = self.new(4097)
        for i in range(2):
            driver.step(i, 2e-9)
        self.assertEqual(self.writes, [((10,) * 4097, 1), ((10,) * 4097, 2)])
        self.assertEqual((driver.dispatched, driver.receipts), (2, 2))
        self.assertEqual(driver.status[2], "unknown")
        self.assertEqual(
            driver.complete(2, Assessment(4, True, "pass", "fail", "pass")), "failure"
        )
        self.assertEqual(driver.status, ("closed", "finished", "failure"))
        self.assertEqual(
            [r["op"] for r in self.log[-4:]], ["finish", "effect", "verify", "exit"]
        )
        with self.assertRaisesRegex(ValueError, "run_already_used"):
            self.a.claim_simulation(driver.pin, self.loaded)

    def paused(self):
        driver = self.new(decide=lambda t, r: Attention("lost", 30) if t else Action((10,), 8))
        driver.step(0, 2e-9)
        driver.step(1, 2e-9)
        return driver

    def test_action_driven_host_can_exit_at_the_ask_tick(self):
        driver = self.paused()
        proof = Assessment(2, True, "unknown", "unknown", "unknown")
        self.assertEqual(driver.complete(1, proof, paused_on_ask=True), "unknown")
        self.assertEqual(driver.now, 2)
        self.assertEqual(self.log[-1]["now"], 2)
        self.assertEqual(self.writes, [((10,), 1)])

    def test_paused_exit_cannot_backdate_proof(self):
        driver = self.paused()
        proof = Assessment(1, True, "pass", "pass", "pass")
        with self.assertRaisesRegex(ValueError, "early_proof"):
            driver.complete(1, proof, paused_on_ask=True)

    def test_paused_exit_cannot_hide_a_write(self):
        driver = self.new()
        driver.step(0, 2e-9)
        with self.assertRaisesRegex(ValueError, "not_paused_on_ask"):
            driver.complete(0, Assessment(0, True, "pass", "pass", "pass"), paused_on_ask=True)

    def test_pause_must_be_immediate(self):
        driver = self.paused()
        driver.step(2, 2e-9)
        with self.assertRaisesRegex(ValueError, "not_paused_on_ask"):
            driver.complete(2, Assessment(4, True, "pass", "pass", "pass"), paused_on_ask=True)

    def test_lost_receipt_is_not_retried(self):
        driver = self.new(apply=lambda values, seq: self.writes.append(seq))
        with self.assertRaisesRegex(RuntimeError, "unconfirmed_dispatch"):
            driver.step(0, 2e-9)
        self.assertTrue(driver.uncertain)
        self.assertEqual(driver.receipts, 0)
        self.assertEqual(driver.status, ("retiring", "vetoed", "unknown"))
        with self.assertRaisesRegex(RuntimeError, "retired_run"):
            driver.step(0, 2e-9)
        self.assertEqual(self.writes, [1])
        self.assertEqual(self.stops, ["unconfirmed_dispatch"])

    def test_maximum_step_at_last_axis_blocks_everything(self):
        driver = self.new(52, decide=lambda t, r: Action((10,) * 51 + (21,), t + 8))
        with self.assertRaisesRegex(ValueError, "step_limit"):
            driver.step(0, 2e-9)
        self.assertEqual(self.writes, [])
        self.assertFalse(driver.uncertain)

    def test_boolean_is_not_an_axis_integer(self):
        driver = self.new(decide=lambda t, r: Action((True,), t + 8))
        with self.assertRaisesRegex(ValueError, "invalid_event"):
            driver.step(0, 2e-9)
        self.assertEqual(self.writes, [])

    def test_no_false_refresh_when_sensor_sleeps(self):
        driver = self.new(sense=lambda t: Reading((1,), t) if t == 0 else None)
        for i in range(4):
            driver.step(i, 2e-9)
        with self.assertRaisesRegex(ValueError, "stale_sample"):
            driver.step(4, 2e-9)
        self.assertEqual((driver.samples, driver.receipts), (1, 4))

    def test_step_reset_and_duplicate_cancel(self):
        driver = self.new()
        driver.step(0, 2e-9)
        with self.assertRaisesRegex(ValueError, "step_discontinuity"):
            driver.step(0, 2e-9)
        self.assertEqual(self.stops, ["step_discontinuity"])
        self.assertEqual(len(self.writes), 1)

    def test_mujoco_reset_retires_the_old_binding(self):
        import mujoco as mj

        model = mj.MjModel.from_xml_string(
            '<mujoco><option timestep="0.000000002"/><worldbody/></mujoco>'
        )
        data = mj.MjData(model)
        driver = self.new()
        engine = MuJoCo(model, data, driver)
        engine.step()
        mj.mj_resetData(model, data)
        with self.assertRaisesRegex(ValueError, "clock_discontinuity"):
            engine.step()
        self.assertEqual(driver.status, ("retiring", "vetoed", "unknown"))
        self.assertEqual(len(self.writes), 1)

    def test_bad_dt(self):
        driver = self.new()
        with self.assertRaisesRegex(ValueError, "wrong_period"):
            driver.step(0, 1e-9)
        self.assertFalse(self.writes)

    def test_pause_after_proposal(self):
        def callback(event):
            if event["op"] == "propose":
                driver.cancel("pause")

        driver = self.new(audit=callback)
        with self.assertRaisesRegex(ValueError, "wrong_phase"):
            driver.step(0, 2e-9)
        self.assertEqual(self.stops, ["pause"])
        self.assertFalse(self.writes)

    def test_attention_requires_delivery_and_later_review(self):
        driver = self.new(
            decide=lambda t, r: Attention("inspect", 30) if t == 0 else Action((2,), t + 8),
            review=lambda now, reading, hint: hint == "continue" and reading.clear,
        )
        driver.step(0, 2e-9)
        with self.assertRaisesRegex(ValueError, "wrong_binding"):
            driver.offer("x", 1, "continue")
        with self.assertRaisesRegex(ValueError, "wrong_request"):
            driver.offer(driver.pin, 2, "continue")
        driver.offer(driver.pin, 1, "continue")
        driver.step(1, 2e-9)
        self.assertEqual(driver.status[0], "review")
        driver.step(2, 2e-9)
        self.assertEqual(driver.status[0], "running")
        self.assertFalse(self.writes)
        driver.step(3, 2e-9)
        self.assertEqual(self.writes, [((2,), 1)])

    def test_waiting_without_advice_expires(self):
        driver = self.new(decide=lambda t, r: Attention("inspect", 4))
        driver.step(0, 2e-9)
        driver.step(1, 2e-9)
        with self.assertRaisesRegex(ValueError, "help_expired"):
            driver.step(2, 2e-9)
        self.assertFalse(self.writes)
        self.assertEqual(driver.status, ("retiring", "help_expired", "unknown"))


if __name__ == "__main__":
    unittest.main()
