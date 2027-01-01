"""Multi-message audit checks beyond the portable single-record cases."""

from pathlib import Path
from unittest import TestCase

from tests.test_locking import SAMPLE
from weftlark.lock import Refusal, canonical, digest, parse
from weftlark.sampling import SamplingLog, check


class Sampling(TestCase):
    def setUp(self):
        example = Path(__file__).parents[1] / "protocol/profiles/execution/sampling-v1-cases.json"
        self.packet = parse(example.read_bytes())["sample"]
        i, f = self.packet["intent"], self.packet["frame"]
        b = SAMPLE["binding"]
        i.update(
            pin=SAMPLE["pin"],
            run=b["run"],
            clock=b["configure"]["clock"],
            calibration=b["artifacts"]["calibration"],
        )
        f.update(clock=i["clock"], calibration=i["calibration"])
        self.log = SamplingLog(SAMPLE, task=i["task"], generation=i["generation"])

    def snapshot(self, *, now=370, used=False, intent=None, frame=None, empty=False):
        i = self.packet["intent"] | (intent or {})
        key = digest(canonical(i))
        f = self.packet["frame"] | {"intent": key} | (frame or {})
        return canonical(
            dict(
                intent=i,
                current=key,
                frame=None if empty else f,
                now_ns=str(now * 1_000_000),
                used=used,
            )
        )

    def test_exposure_and_help_are_independent(self):
        self.log.append(self.snapshot(now=360, empty=True))
        pending = dict(ready_ns=None, quality="unknown")
        self.log.append(self.snapshot(now=364, frame=pending | {"arrived_ns": None}))
        self.log.append(self.snapshot(now=365, frame=pending))
        for _ in range(10):
            self.assertEqual(self.log.append(self.snapshot())["state"], "available")
        self.assertEqual(self.log.append(self.snapshot(used=True))["state"], "used")
        with self.assertRaisesRegex(Refusal, "closed_opportunity"):
            self.log.append(self.snapshot(used=True))
        for k in range(2):
            self.log.append(
                self.snapshot(
                    intent=dict(
                        opportunity=f"other.{k}", request=False, reason="defer", help=4
                    ),
                    empty=True,
                )
            )
        self.assertEqual(
            self.log.counts(),
            dict(
                opportunities=3,
                requested=1,
                help_links=1,
                exposures=1,
                arrivals=1,
                ready=1,
                used=1,
                skipped=2,
                pending=0,
                available=0,
                fallback=0,
            ),
        )

    def test_original_frame_cannot_be_retimed_or_reclaimed(self):
        self.log.append(self.snapshot())
        for f in (
            {"id": "other"},
            {"sampled_ns": "360000001"},
            {"quality": "fail"},
            {"arrived_ns": "369000000"},
            {"evidence": "0" * 64},
        ):
            with self.assertRaisesRegex(Refusal, "changed_frame"):
                self.log.append(self.snapshot(frame=f))
        with self.assertRaisesRegex(Refusal, "changed_intent"):
            self.log.append(self.snapshot(intent={"reason": "easy"}))
        with self.assertRaisesRegex(Refusal, "reused_frame"):
            self.log.append(self.snapshot(intent={"opportunity": "another"}))
        self.log.append(self.snapshot(used=True))
        self.assertEqual(self.log.counts()["used"], 1)

    def test_no_reopening_on_timeout_or_clock_rewind(self):
        self.log.append(self.snapshot(now=369, empty=True))
        with self.assertRaisesRegex(Refusal, "clock_regression"):
            self.log.append(self.snapshot(now=368, empty=True))
        with self.assertRaisesRegex(Refusal, "backdated_delivery"):
            self.log.append(self.snapshot())
        self.assertEqual(self.log.append(self.snapshot(empty=True))["reason"], "missing")
        with self.assertRaisesRegex(Refusal, "closed_opportunity"):
            self.log.append(self.snapshot(used=True))
        self.assertEqual(self.log.counts()["arrivals"], 0)

    def test_recomputed_digest_is_not_a_binding(self):
        for mutation in (
            {"pin": "0" * 64},
            {"run": "other"},
            {"task": "another"},
            {"generation": 2},
        ):
            raw = self.snapshot(intent=mutation)
            self.assertIsNone(check(raw)["error"])
            with self.assertRaisesRegex(Refusal, "wrong_binding"):
                self.log.append(raw)

    def test_no_truth_or_fabricated_authority(self):
        packet = parse(self.snapshot())
        for extra in ({"override": True}, {"passed": True}, {"write": [1]}, {"score": 0}):
            self.assertEqual(check(canonical(packet | extra))["error"], "invalid_sampling")
        self.assertEqual(check(b"null")["error"], "invalid_sampling")
