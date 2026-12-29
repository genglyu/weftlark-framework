import unittest
from dataclasses import replace

from embodied_intelligence.demo import episode
from embodied_intelligence.experience import Episode


class ExperienceTests(unittest.TestCase):
    def test_reusing_an_observation_does_not_create_new_evidence(self):
        for resource in ("hand", "base"):
            summary = episode(resource).summary()
            self.assertEqual(summary["ticks"], 9)
            self.assertEqual(summary["distinct_observations"], 6)
            self.assertEqual(summary["candidates"], 7)
            self.assertEqual(summary["rejections"], {"stale_sample": 1, "expired_reference": 1})
            self.assertEqual(summary["task_outcome"], "unknown")

    def test_decision_consistency(self):
        decision = episode("hand").decisions[0]
        for changes in (
            {"rejection": "also rejected"},
            {"candidate": None},
            {"candidate": replace(decision.candidate, sequence=42)},
            {"observation": replace(decision.observation, arrived_ns=1)},
            {"observation": replace(decision.observation, generation=2)},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(decision, **changes)

    def test_history_integrity(self):
        run = episode("hand")
        first, second = run.decisions[:2]
        conflicting = replace(second.observation, values=(0.1, 0.2))
        for decisions in (
            (),
            (second, first),
            (first, replace(second, observation=conflicting)),
            (first, episode("base").decisions[1]),
            (replace(first, candidate=replace(first.candidate, task_id="other")),),
        ):
            with self.subTest(decisions=decisions), self.assertRaises(ValueError):
                Episode(run.skill, decisions)
