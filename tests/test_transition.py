"""Checks on incremental use, timing and domain assumptions beyond the corpus."""

from copy import deepcopy
from pathlib import Path
from unittest import TestCase

from examples import transition_model as model
from weftlark.lock import Refusal, canonical, digest, parse
from weftlark.transition import Consult, check


def sample():
    path = Path(__file__).parents[1] / "protocol/profiles/execution/transition-v1-cases.json"
    trace = parse(path.read_bytes())["sample"]
    key = digest(canonical(trace["intent"]))
    for item in trace["checks"]:
        item["current"] = key
        if item["reply"]:
            item["reply"]["intent"] = key
    return trace


class Transition(TestCase):
    def setUp(self):
        data = sample()
        self.intent, self.items = data["intent"], data["checks"]

    def test_identity_includes_environment_and_constraints(self):
        q = Consult(self.intent)
        for name, value in (
            ("pin", "d" * 64),
            ("contract", "f" * 64),
            ("task", "other"),
            ("consult", "tilt.2"),
            ("generation", 2),
            ("target", "retract"),
            ("recovery_ns", "13"),
            ("clock", "other"),
        ):
            newer = Consult(self.intent | {name: value})
            self.assertNotEqual(newer.id, q.id)
            with self.assertRaisesRegex(Refusal, "obsolete_consult"):
                newer.inspect(self.items[0])
            with self.assertRaisesRegex(Refusal, "closed_transition"):
                newer.inspect(self.items[0] | {"current": newer.id})

    def test_mutations_cannot_extend_the_frozen_deadline(self):
        q = Consult(self.intent)
        self.intent["limit_ns"] = "52"
        self.items[-1]["now_ns"] = "33"
        decisions = [q.inspect(item) for item in self.items]
        self.assertEqual(
            [d["reason"] for d in decisions], ["pending", "reobserve", "transfer_late"]
        )
        with self.assertRaisesRegex(Refusal, "closed_transition"):
            q.inspect(self.items[-1])

    def test_bad_suffix_overrides_decision_not_earlier_physical_actions(self):
        q = Consult(self.intent)
        self.assertEqual(q.inspect(self.items[0])["state"], "keep")
        bad = self.items[1] | {"future": True}
        with self.assertRaisesRegex(Refusal, "invalid_transition"):
            q.inspect(bad)
        with self.assertRaisesRegex(Refusal, "closed_transition"):
            q.inspect(self.items[1])
        data = dict(intent=self.intent, checks=[self.items[0] | {"current": None}, bad])
        self.assertEqual(
            check(canonical(data)), dict(error="invalid_transition", decisions=None)
        )

    def test_sufficient_margin_has_one_cutoff(self):
        for reserve in range(32):
            for transfer in range(2, 32):
                q = Consult(
                    self.intent | dict(recovery_ns=str(reserve), transfer_ns=str(transfer))
                )
                item = deepcopy(self.items[0])
                item.update(
                    current=q.id, reply=dict(intent=q.id, recommend=True, arrived_ns="17")
                )
                outcome = q.inspect(item)
                self.assertEqual(outcome["state"] == "offer", reserve + transfer <= 30)
                self.assertEqual(q.closed, outcome["state"] == "protect")

    def test_repeated_maintain_cannot_refresh_the_horizon(self):
        n = 4096
        t = 10 + n * 2
        q = Consult(
            self.intent
            | dict(
                review_ns="2",
                transfer_ns="2",
                until_ns=str(t + 4),
                limit_ns=str(t + 14),
                deadline_ns=str(t + 15),
            )
        )
        for i in range(n + 1):
            now = str(12 + 2 * i)
            f = self.items[0]["frame"] | dict(sample=i + 1, sampled_ns=now, error_ns="0")
            d = q.inspect(self.items[0] | dict(current=q.id, frame=f, now_ns=now))
            if i < n:
                self.assertEqual(d["state"], "keep")
            else:
                self.assertEqual(d, dict(state="protect", reason="transfer_late"))

    def test_model_must_refuse_shorter_unverified_budgets(self):
        model.review_model()
        with self.assertRaises(ValueError):
            model.bounds(
                model.ENTRY,
                model.GAIN,
                10,
                model.target,
                model.CAPTURE,
                model.GOAL,
                1,
                model.RECOVERABLE,
            )
        with self.assertRaises(ValueError):
            model.bounds(
                model.RECOVERABLE,
                model.BRAKE,
                20,
                lambda _: 0.0,
                model.REST,
                0.0,
                model.DWELL,
                model.ALLOWED,
            )
