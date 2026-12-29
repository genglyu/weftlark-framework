import ast
import inspect
import unittest
from dataclasses import fields, replace

from embodied_intelligence.contracts import Frame, Order, Sample, SkillRequest
from embodied_intelligence.control import feedback, motion
from embodied_intelligence.demo import HAND, MS, trace
from embodied_intelligence.planning import mission, skills


class LayerTests(unittest.TestCase):
    def setUp(self):
        self.order = Order("task-1", "shape", 30 * MS)
        self.mission = mission.assign(self.order, frozenset({"hand", "base"}))
        self.skill = skills.select_skill(self.mission, generation=2)
        self.sample = Sample("hand", 2, "encoder", 0, 0, (0.0, 0.0))

    def test_assignment_and_selection(self):
        with self.assertRaisesRegex(ValueError, "no_available_resource"):
            mission.assign(self.order, frozenset({"base"}))
        self.assertEqual(self.mission.resource, "hand")
        self.assertEqual(self.skill.request(), SkillRequest("hand", "flex", 2, 30 * MS))
        self.assertEqual(
            {f.name for f in fields(SkillRequest)},
            {"resource", "name", "generation", "deadline_ns"},
        )

    def test_same_skill_can_generate_different_references(self):
        request = self.skill.request()
        first = motion.reference(HAND, request, self.sample, 0, 0)
        moved = replace(self.sample, sampled_ns=4 * MS, arrived_ns=4 * MS, values=(0.05, 0.07))
        second = motion.reference(HAND, request, moved, 4 * MS, 1)
        self.assertNotEqual(first.target, second.target)
        self.assertEqual(first.generation, second.generation)
        self.assertEqual(second.expires_ns, 14 * MS)

    def test_motion_rejects_unusable_observation(self):
        for sample in (
            replace(self.sample, resource="base"),
            replace(self.sample, generation=1),
            replace(self.sample, arrived_ns=MS),
            replace(self.sample, stream="other"),
        ):
            with self.subTest(sample=sample), self.assertRaises(ValueError):
                motion.reference(HAND, self.skill.request(), sample, 0, 0)
        with self.assertRaisesRegex(ValueError, "unavailable_observation"):
            motion.reference(HAND, self.skill.request(), self.sample, 8 * MS, 0)

    def test_replace_only_local_feedback(self):
        calls = []

        def no_correction(frame):
            calls.append(frame.reference.sequence)
            return (0.0, 0.0)

        self.assertEqual(
            {f.name for f in fields(Frame)}, {"reference", "samples", "previous", "now_ns"}
        )
        original = list(trace("hand"))
        changed = list(trace("hand", policy=no_correction))
        self.assertEqual(calls, [0, 0, 0, 1, 1, 1, 1])
        self.assertNotEqual(
            original[1]["candidate"]["values"], changed[1]["candidate"]["values"]
        )
        self.assertEqual(
            [row.get("reason") for row in original], [row.get("reason") for row in changed]
        )

    def test_policy_modules_only_import_their_own_contracts(self):
        # Static dependency check, not an isolation boundary for untrusted code.
        for module, allowed in (
            (mission, {"Mission", "Order"}),
            (skills, {"Mission", "Skill"}),
            (motion, {"Profile", "Reference", "Sample", "SkillRequest"}),
            (feedback, {"Frame", "Vector"}),
        ):
            with self.subTest(module=module.__name__):
                for node in ast.walk(ast.parse(inspect.getsource(module))):
                    if isinstance(node, ast.Import):
                        for alias in node.names:
                            self.assertNotEqual(
                                alias.name.split(".")[0], "embodied_intelligence"
                            )
                    if isinstance(node, ast.ImportFrom):
                        if (
                            node.level
                            or (node.module or "").split(".")[0] == "embodied_intelligence"
                        ):
                            self.assertEqual((node.level, node.module), (2, "contracts"))
                            self.assertLessEqual({a.name for a in node.names}, allowed)
