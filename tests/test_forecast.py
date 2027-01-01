"""Prediction is an optional, cancellable computation outside execution."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from weftlark.forecast import Rehearsal, check, predict
from weftlark.lock import BEHAVIOR, ENVIRONMENT, Archive, Refusal, canonical, parse


class Forecast(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.archive = Archive(tmp.name)
        self.now = 3
        config = parse((Path(__file__).parents[1] / "protocol/profiles/runtime/lock-v1-cases.json").read_bytes())[
            "sample"
        ]["binding"]["configure"]
        b = {k: k.encode() for k in BEHAVIOR}
        e = {k: k.encode() for k in ENVIRONMENT}
        release = self.archive.publish(config, b)
        self.pin = self.archive.prepare(release, config, e, world="simulation", run="test")
        self.inspection = self.archive.claim_simulation(self.pin, b | e)
        self.desk = self.open()
        self.options = dict(
            snapshot=b"past",
            method=b"rig",
            request=0,
            until_ns=13,
            jobs=[("A", "dry"), ("A", "wet"), ("B", "wet")],
        )
        self.key = self.desk.ask(**self.options)
        self.calls = []

    def open(self):
        return Rehearsal(
            self.archive,
            self.inspection,
            task="test",
            generation=2,
            goal="pick",
            clock=lambda: self.now,
        )

    def model(self, evidence, config, name, case):
        self.assertEqual((evidence, config), (b"past", b"rig"))
        self.calls.append((name, case))
        return ("unknown" if (name, case) == ("A", "wet") else "pass", (name + case).encode())

    def evaluate(self, key=None, **kwargs):
        return predict(
            self.archive, key or self.key, self.model, lambda rows: rows[0].candidate, **kwargs
        )

    def test_plan_review_and_abstain(self):
        answer = self.evaluate()
        result, packet = self.desk.accept(self.key, answer)
        self.assertEqual(self.calls, self.options["jobs"])
        self.assertEqual(result, dict(error=None, stage="plan", hint="B"))
        self.assertEqual(result, check(canonical(packet)))
        with self.assertRaisesRegex(Refusal, "obsolete_forecast"):
            self.desk.accept(self.key, answer)
        for budget in (0, 1, 2):
            k = self.desk.ask(**(self.options | {"request": 3}))
            reply = self.evaluate(k, budget=budget)
            self.assertEqual(len(reply["predictions"]), budget)
            self.assertEqual(
                self.desk.accept(k, reply)[0], dict(error=None, stage="review", hint=None)
            )

    def test_supersession_cancellation_and_restart(self):
        old = self.evaluate()
        new = self.desk.ask(**self.options)
        with self.assertRaisesRegex(Refusal, "obsolete_forecast"):
            self.desk.accept(self.key, old)
        with self.assertRaisesRegex(Refusal, "wrong_query"):
            self.desk.accept(new, old)
        self.desk.retire()
        with self.assertRaisesRegex(Refusal, "obsolete_forecast"):
            self.desk.accept(new, self.evaluate(new))
        other = self.open()
        self.assertNotIn(other.ask(**self.options), (self.key, new))
        with self.assertRaisesRegex(Refusal, "obsolete_forecast"):
            other.accept(self.key, old)

    def test_no_relabelled_trajectories(self):
        out = self.evaluate()
        with self.assertRaisesRegex(Refusal, "inadmissible"):
            self.desk.accept(self.key, out | {"choice": "A"})
        p = out["predictions"]
        p[1]["trace"] = p[2]["trace"]
        with self.assertRaisesRegex(Refusal, "wrong_trace"):
            self.desk.accept(self.key, out)

    def test_missing_evidence(self):
        out = self.evaluate()
        trace = parse(self.archive.read(out["predictions"][0]["trace"]))
        (self.archive.root / trace["data"]).unlink()
        with self.assertRaises(FileNotFoundError):
            self.desk.accept(self.key, out)

    def test_slow_clock_advance(self):
        def stop():
            self.now += 5
            return self.now >= 13

        out = self.evaluate(stop=stop)
        self.assertEqual(len(self.calls), 1)
        with self.assertRaisesRegex(Refusal, "expired_forecast"):
            self.desk.accept(self.key, out)

    def test_many_branches_no_matrix(self):
        k = self.desk.ask(**(self.options | {"jobs": [("A", str(i)) for i in range(1025)]}))
        out = self.evaluate(k)
        self.assertEqual(len(out["predictions"]), 1025)
        self.assertEqual(self.desk.accept(k, out)[0]["hint"], "A")

    def test_one_consumer(self):
        out = self.evaluate()

        def receive(_):
            try:
                return self.desk.accept(self.key, out)[0]["hint"]
            except Refusal as exc:
                return str(exc)

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(receive, range(8)))
        self.assertEqual(results.count("B"), 1)
        self.assertEqual(results.count("obsolete_forecast"), 7)
