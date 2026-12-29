import unittest
from dataclasses import replace

from embodied_intelligence.contracts import Axis, Mission, Profile, Reference, Sample, Skill
from embodied_intelligence.control import Rejected, Session
from embodied_intelligence.demo import trace

PROFILE = Profile("arm", (Axis("q", "rad", -1, 1, 0.125, 0.25),), 10, (("q", 30),))
SKILL = Skill(Mission("m", "arm", "align", 250), "reach", 7, 220)
REF = Reference("arm", 7, 0, 100, 200, (0.125,), (-0.25,), (0.125,))
OBS = Sample("arm", 7, "q", 100, 100, (0.0,))


def make(action=(0.0,), profile=PROFILE, initial=(0.0,)):
    session = Session(profile, SKILL, initial, lambda frame: action)
    session.submit(REF, 100)
    return session


class ControllerTests(unittest.TestCase):
    def test_reference_reused_until_strict_expiry(self):
        session = make()
        self.assertEqual(session.step(100, (OBS,)).values, (0.125,))
        self.assertEqual(session.step(110, (OBS,)).sequence, 0)
        with self.assertRaisesRegex(Rejected, "stale_sample"):
            session.step(120, (OBS,))
        with self.assertRaisesRegex(Rejected, "expired_reference"):
            session.step(190, (replace(OBS, sampled_ns=190, arrived_ns=190),))

    def test_clock_and_tick_overlap(self):
        session = make()
        session.step(100, (OBS,))
        with self.assertRaisesRegex(Rejected, "overlapping_tick"):
            session.step(109, (OBS,))
        with self.assertRaisesRegex(Rejected, "clock_regression"):
            session.step(108, (OBS,))

    def test_reference_rejections_do_not_consume_sequence(self):
        session = make()
        for changes in (
            {"sequence": 0},
            {"generation": 8},
            {"resource": "other"},
            {"starts_ns": 101},
            {"expires_ns": 221},
            {"target": (1.1,)},
            {"lower": (-0.5,)},
            {"upper": (-0.1,)},
            {"target": (0, 0)},
            {"target": (float("nan"),)},
            {"sequence": True},
        ):
            bad = replace(REF, **({"sequence": 1} | changes))
            with self.subTest(changes=changes), self.assertRaises(Rejected):
                session.submit(bad, 100)
        session.submit(replace(REF, sequence=1), 100)
        self.assertEqual(session.step(100, (OBS,)).sequence, 1)

    def test_missing_and_unavailable_feedback(self):
        calls = []
        session = Session(PROFILE, SKILL, (0.0,), lambda f: calls.append(f))
        session.submit(REF, 100)
        for samples in (
            (),
            (OBS, OBS),
            (replace(OBS, stream="other"),),
            (replace(OBS, generation=6),),
            (replace(OBS, resource="other"),),
            (replace(OBS, arrived_ns=101),),
            (replace(OBS, sampled_ns=101),),
            (replace(OBS, values=(float("inf"),)),),
        ):
            with self.subTest(samples=samples), self.assertRaises(Rejected):
                session.step(100, samples)
        self.assertEqual(calls, [])

    def test_consistent_feedback(self):
        session = make()
        session.step(100, (OBS,))
        with self.assertRaisesRegex(Rejected, "sample_regression"):
            session.step(110, (replace(OBS, sampled_ns=99),))
        with self.assertRaisesRegex(Rejected, "conflicting_sample"):
            session.step(110, (replace(OBS, values=(0.45,)),))
        session.step(110, (OBS,))

    def test_multistream_order(self):
        profile = replace(PROFILE, freshness_ns=(("q", 30), ("v", 50)))
        session = Session(profile, SKILL, (0.0,), lambda frame: frame.samples[0].values)
        session.submit(REF, 100)
        result = session.step(100, (replace(OBS, stream="v", values=(-1.0,)), OBS))
        self.assertEqual(result.values, (0.125,))

    def test_signed_corrections_and_step_limit(self):
        self.assertEqual(make((-1.0,)).step(100, (OBS,)).values, (-0.125,))
        clipped = make((1.0,)).step(100, (OBS,))
        self.assertEqual((clipped.values, clipped.limited), ((0.125,), (True,)))
        session = make((1.0,), initial=(0.125,))
        session.submit(replace(REF, sequence=1, upper=(0.0,)), 100)
        self.assertEqual(session.step(100, (OBS,)).values, (0.125,))

    def test_empty_intersection_preserves_state(self):
        session = make()
        session.submit(replace(REF, sequence=1, target=(1.0,)), 100)
        with self.assertRaisesRegex(Rejected, "infeasible_step"):
            session.step(100, (OBS,))
        session.submit(replace(REF, sequence=2), 100)
        self.assertEqual(session.step(100, (OBS,)).values, (0.125,))

    def test_policy_validation(self):
        for action in [(1.01,), (True,), (float("nan"),), (1, 0)]:
            with self.subTest(action=action), self.assertRaises(Rejected):
                make(action).step(100, (OBS,))

    def test_binding(self):
        for invalid in (
            replace(PROFILE, tick_ns=0),
            replace(PROFILE, freshness_ns=()),
            replace(PROFILE, axes=PROFILE.axes * 2),
            replace(PROFILE, resource="leg"),
        ):
            with self.subTest(profile=invalid), self.assertRaises(Rejected):
                make(profile=invalid)
        with self.assertRaisesRegex(Rejected, "skill_deadline"):
            Session(PROFILE, replace(SKILL, deadline_ns=251), (0.0,), lambda f: (0.0,))

    def test_two_rates_same_failure_semantics(self):
        for name, dt in (("hand", 2_000_000), ("base", 20_000_000)):
            events = list(trace(name))
            self.assertEqual(events, list(trace(name)))
            rejects = [(e["now_ns"], e["reason"]) for e in events if e["status"] == "rejected"]
            self.assertEqual(rejects, [(3 * dt, "stale_sample"), (8 * dt, "expired_reference")])
            self.assertEqual(events[4]["candidate"]["sequence"], 1)
            self.assertEqual(len(events), 9)
