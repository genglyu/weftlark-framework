"""Synthetic callback sequences through the one-slot monitor and Rust checker."""

import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from weftlark.lock import Archive, canonical, digest, parse
from weftlark.sim.residual import Monitor


class MonitorEvents(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.archive = Archive(directory.name)
        self.log = []
        self.watch = Monitor(self.archive, self.log.append)
        fixture = parse(Path("protocol/profiles/execution/residual-v1-cases.json").read_bytes())["sample"]
        self.p = fixture["prediction"] | dict(action=digest(canonical([20])))
        self.frame = fixture["frame"]
        self.pin = self.p["pin"]
        self.event("delegate", 0, task="align", generation=5)

    def event(self, op, now, **kw):
        self.watch(dict(pin=self.pin, now=now, op=op, **kw))

    def dispatch(self):
        key = self.watch.register(self.p, 8)
        self.event("propose", 9, seq=7, values=(20,))
        self.event("commit", 10, seq=7, ends_ns=20, values=(20,))
        return key

    def test_no_write_no_evidence(self):
        key = self.watch.register(self.p, 8)
        with self.assertRaisesRegex(ValueError, "inactive_prediction"):
            self.watch.register(self.p, 8)
        self.assertEqual(self.watch.compare(key, None, 9), ("pending", "no_write"))
        self.assertEqual(self.watch.compare(key, None, 35), ("inconclusive", "no_write"))
        with self.assertRaisesRegex(ValueError, "obsolete_prediction"):
            self.watch.compare(key, None, 35)

    def test_advice_does_not_enable_registration(self):
        self.event("ask", 5)
        self.event("advise", 6)
        with self.assertRaisesRegex(ValueError, "inactive_prediction"):
            self.watch.register(self.p, 8)
        self.event("resume", 8)
        self.watch.register(self.p, 8)

    def test_wait_then_use_once(self):
        key = self.dispatch()
        self.p["bands"][0]["low"] = 123
        self.assertEqual(self.watch.compare(key, self.frame, 29), ("pending", "unconfirmed"))
        self.event("ack", 30, seq=7)
        self.assertEqual(self.watch.compare(key, self.frame, 30), ("consistent", None))
        with self.assertRaisesRegex(ValueError, "obsolete_prediction"):
            self.watch.compare(key, self.frame, 31)
        last = parse(self.archive.read(self.log[-1]["packet"]))
        self.assertEqual(last["prediction"]["bands"][0]["low"], -20)
        self.assertEqual(last["write"]["ack_ns"], "30")

    def test_foreign_measurement_does_not_consume_a_valid_slot(self):
        key = self.dispatch()
        self.event("ack", 11, seq=7)
        with self.assertRaisesRegex(ValueError, "wrong_frame"):
            self.watch.compare(key, self.frame | {"after_seq": 8}, 30)
        measurement = deepcopy(self.frame)
        measurement["bands"][0].update(low=21, high=24)
        self.assertEqual(self.watch.compare(key, measurement, 30), ("contradicted", None))
        self.assertIsNone(self.watch.current)

    def test_cannot_relabel_an_unpredicted_control(self):
        self.watch.register(self.p, 8)
        with self.assertRaisesRegex(ValueError, "wrong_write"):
            self.event("propose", 9, seq=7, values=(19,))
        self.event("propose", 9, seq=7, values=(20,))
        with self.assertRaisesRegex(ValueError, "wrong_write"):
            self.event("commit", 10, seq=7, values=(24,), ends_ns=20)

    def test_barrier_supersedes_a_prediction(self):
        key = self.dispatch()
        self.event("ack", 11, seq=7)
        self.event("veto", 12)
        self.assertEqual(self.log[-2]["op"], "discard_prediction")
        with self.assertRaisesRegex(ValueError, "obsolete_prediction"):
            self.watch.compare(key, self.frame, 30)
        with self.assertRaisesRegex(ValueError, "inactive_prediction"):
            self.watch.register(self.p, 31)
