"""Real MuJoCo + native Rust smoke and adversarial checks for the attention bench."""

import unittest
from dataclasses import replace
from tempfile import TemporaryDirectory

from examples.attention import feedback, memory, replay, study
from examples.attention.bench import TICK, Scene, trial
from weftlark.lock import Archive, canonical, parse


class Interrupts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.store = Archive(directory.name)
        rows = []
        for seed in study.TEACHING:
            scene = Scene(seed, "reversed")
            row = trial(cls.store, f"learn.{seed}", scene)
            replay.verify(cls.store, row, scene)
            rows.append(row)
        cls.samples = [memory.extract(cls.store, r["evidence"]) for r in rows]
        cls.candidates = study.practice(rows, cls.store)
        cls.count = 0

    def exercise(self, scene):
        type(self).count += 1
        learned = self.candidates.get(scene.method)
        row = trial(self.store, f"check.{self.count}", scene, learned)
        record = replay.verify(self.store, row, scene, learned)
        return row, record

    def test_goal_change_does_not_disprove_arm_motion(self):
        row, unused = self.exercise(Scene(8413))
        self.assertEqual(
            (row["result"], row["asks"], row["contradictions"]), ("success", [], [])
        )

    def test_lucky_completion_does_not_validate_model(self):
        row, unused = self.exercise(Scene(8413, "reversed", "visual"))
        self.assertEqual((row["result"], row["contradictions"][:2]), ("success", [1, 2]))

    def test_new_view_before_review_and_before_dispatch(self):
        row, record = self.exercise(Scene(8413, "reversed"))
        self.assertEqual(row["result"], "success")
        events = [(e["now"] // TICK, e["op"]) for e in record["events"]]
        selected = [
            p for p in events if p[1] in ("camera", "commit", "ask", "advise", "resume")
        ]
        self.assertEqual(
            selected[:9],
            [
                (0, "camera"),
                (0, "commit"),
                (1, "camera"),
                (1, "ask"),
                (2, "advise"),
                (3, "camera"),
                (3, "resume"),
                (4, "camera"),
                (4, "commit"),
            ],
        )
        self.assertEqual([s["seq"] for s in record["history"][:5]], [1, 1, 1, 1, 2])
        self.assertNotEqual(record["history"][0]["q_rad"], record["history"][1]["q_rad"])

    def test_expiry_precedes_advice_or_review(self):
        for delay, delivered in [(2, True), (3, True), (4, False)]:
            with self.subTest(delay=delay):
                r, d = self.exercise(Scene(8413, "reversed", delay=delay))
                self.assertEqual(any(e["op"] == "advise" for e in d["events"]), delivered)
                if delay == 2:
                    self.assertEqual(r["resumes"], [4])
                else:
                    self.assertEqual(
                        (r["result"], r["cause"], r["commands"], r["ticks"]),
                        ("unknown", "help_expired", 1, 5),
                    )

    def test_wrong_sign_or_motionless_actuator_not_accepted(self):
        for sc in [
            Scene(8413, "reversed", advice="wrong"),
            Scene(8413, "stalled", advice="negative"),
            Scene(8413, "reversed", advice="silence"),
        ]:
            row, _ = self.exercise(sc)
            self.assertEqual(
                (row["commands"], row["resumes"], row["result"]), (1, [], "unknown")
            )

    def test_support_can_disappear_between_resume_and_first_write(self):
        # The load vanishes during the first physical step after review.
        r, _ = self.exercise(Scene(8413, load_ticks=3))
        self.assertEqual(r["resumes"], [3])
        self.assertEqual(r["asks"], ["motion_conflict", "changed_after_review"])
        self.assertEqual((r["commands"], r["result"]), (1, "unknown"))

    def test_no_stale_measurement(self):
        r, d = self.exercise(Scene(8413, "unmarked"))
        self.assertEqual(r["asks"], ["unresolved_markers"])
        self.assertTrue(any(e["op"] == "camera" for e in d["events"]))
        self.assertFalse(any(e["op"] == "lost_camera" for e in d["events"]))
        r, d = self.exercise(Scene(8413, "reversed", blind=(1,)))
        comp = next(e for e in d["events"] if e["op"] == "compare")
        self.assertEqual((comp["state"], comp["reason"]), ("pending", "missing"))
        self.assertIsNone(parse(self.store.read(comp["packet"]))["frame"])
        self.assertEqual(r["asks"], ["no_image"])
        r, _ = self.exercise(Scene(8413, "reversed", blind=(3,)))
        self.assertEqual(r["resumes"], [4])
        r, _ = self.exercise(Scene(8413, "reversed", blind=(4,)))
        self.assertEqual((r["resumes"], r["commands"], r["asks"][-1]), ([3], 1, "no_image"))
        r, _ = self.exercise(Scene(8413, blind=(12,)))
        self.assertEqual((r["physical"], r["result"]), ("pass", "unknown"))

    def test_support_requires_distinct_episodes_and_version(self):
        with self.assertRaisesRegex(ValueError, "insufficient_support"):
            memory.fit(self.samples[:3])
        with self.assertRaisesRegex(ValueError, "duplicate_support"):
            memory.fit(self.samples + [self.samples[0]])
        with self.assertRaisesRegex(ValueError, "mixed_support"):
            memory.fit([replace(self.samples[0], parent="0" * 64)] + self.samples[1:])
        with self.assertRaisesRegex(ValueError, "wrong_memory"):
            trial(self.store, "absent", Scene(9101, "reversed", "memory"))
        with self.assertRaisesRegex(ValueError, "wrong_confirmation"):
            trial(
                self.store,
                "mismatch",
                Scene(9101, "reversed", "memory"),
                self.candidates["confirm"],
            )
        with self.assertRaisesRegex(ValueError, "wrong_parent"):
            data = parse(self.candidates["memory"]) | dict(parent="0" * 64)
            trial(self.store, "foreign", Scene(9101, "reversed", "memory"), canonical(data))

    def test_memory_is_optional_and_removable(self):
        a, _ = self.exercise(Scene(9101, "reversed", "ask"))
        b, _ = self.exercise(Scene(9101, "reversed", "memory"))
        c, _ = self.exercise(Scene(9101, "reversed", "confirm"))
        d, _ = self.exercise(Scene(9101, "reversed", "ask"))
        self.assertEqual(
            [a["asks"], b["recalls"], c["recalls"], d["asks"]],
            [["motion_conflict"], [1], [2], ["motion_conflict"]],
        )
        self.assertEqual(parse(self.store.read(b["release"]))["parent"], a["release"])
        self.assertEqual(a["release"], d["release"])
        self.assertNotEqual(a["pin"], d["pin"])
        self.assertNotEqual(b["release"], c["release"])

    def test_transient_and_persistent_load(self):
        a, _ = self.exercise(Scene(8413, method="memory", load_ticks=1))
        b, _ = self.exercise(Scene(8413, method="confirm", load_ticks=1))
        c, d = self.exercise(Scene(8413, method="confirm", load_ticks=1, advice="retest"))
        e, _ = self.exercise(Scene(8413, method="confirm", load_ticks=2, advice="retest"))
        self.assertEqual(a["recalls"], [1])
        self.assertEqual(
            (b["recalls"], b["asks"], b["commands"]), ([], ["unstable_support"], 1)
        )
        self.assertEqual((c["resumes"], c["result"]), ([4], "success"))
        self.assertEqual([x["now"] // TICK for x in d["events"] if x["op"] == "retest"], [5])
        self.assertEqual((e["recalls"], e["result"]), ([2], "unknown"))

    def test_failed_retest_not_used_for_task(self):
        r, _ = self.exercise(
            Scene(8413, method="confirm", load_ticks=1, advice="retest", failure_at=5)
        )
        self.assertEqual(
            (r["asks"], r["commands"], r["result"]),
            (["unstable_support", "failed_retest"], 2, "unknown"),
        )
        self.assertIsNone(memory.extract(self.store, r["evidence"]))

    def test_replay_checks_commit_comparison_and_motion(self):
        sc = Scene(8413, "reversed")
        r, _ = self.exercise(sc)
        for field, expected in [
            ("commit", "unexpected_event_commit"),
            ("compare", "unexpected_event_compare"),
            ("history", "wrong_trajectory"),
            ("resume", "unexpected_event_resume"),
        ]:
            with self.subTest(field=field):
                trace = parse(self.store.read(r["evidence"]))
                if field == "history":
                    trace["history"][1]["error_mm"] = 0.0
                else:
                    event = next(e for e in trace["events"] if e["op"] == field)
                    if field == "commit":
                        event["values"][0] += 1
                    elif field == "compare":
                        event["state"] = "consistent"
                    else:
                        event["sample"] -= 1
                changed = r | dict(evidence=self.store.put(canonical(trace)))
                with self.assertRaisesRegex(ValueError, expected):
                    replay.verify(self.store, changed, sc)

    def test_discriminating_motion_requires_separation_and_room(self):
        self.assertIsNone(feedback.choose_test((0j, 1j, 2j), (0, 0), (-200, 200)))
        self.assertIsNone(feedback.choose_test((0j, 100j, 200j), (0, 0), (-9, 200)))
        pulse, gap = feedback.choose_test((0j, 100j, 200j), (0, 0), (-200, 200))
        self.assertEqual(pulse, -25)
        self.assertGreater(gap, 0)

    def test_active_test_vs_wait_for_two_ticks(self):
        for direction, load, expected in [
            ("reversed", 0, "success"),
            ("normal", 2, "success"),
            ("normal", 4, "success"),
            ("normal", 6, "unknown"),
        ]:
            scene = Scene(8413, direction, "active", advice="retest", load_ticks=load)
            row, trace = self.exercise(scene)
            tests = [e for e in trace["events"] if e["op"] == "test_direction"]
            self.assertEqual(len(tests), 1)
            self.assertEqual(tests[0]["now"], TICK)
            self.assertEqual(row["recalls"], [2] if not load else [])
            self.assertEqual(row["result"], expected)

    def test_probe_permission_and_missing_probe_observation(self):
        r, d = self.exercise(Scene(8413, "reversed", "active", probe_allowed=False))
        self.assertFalse(any(e["op"] == "test_direction" for e in d["events"]))
        self.assertEqual((r["recalls"], r["asks"]), ([], ["motion_conflict"]))
        r, _ = self.exercise(Scene(8413, method="probe", probe_allowed=False))
        self.assertEqual((r["commands"], r["asks"]), (0, ["probe_denied"]))
        r, _ = self.exercise(Scene(8413, "reversed", "active", blind=(2,)))
        self.assertEqual((r["commands"], r["recalls"], r["result"]), (2, [], "unknown"))

    def test_frozen_training_set(self):
        cases = list(study.evaluation())
        self.assertFalse(set(study.TEACHING) & {s.seed for _, s in cases})
        self.assertEqual(len(cases), len({study.identity(t, s) for t, s in cases}))

    def test_hand_written_comparison_does_not_consume_examples(self):
        a, b = (parse(self.candidates[k]) for k in ("authored", "active"))
        self.assertEqual(a["support"], [])
        self.assertEqual((a["parent"], a["check"]), (b["parent"], b["check"]))
        self.assertNotEqual(a["bounds"], b["bounds"])
        self.assertEqual(set(study.ABLATION) & set(study.DIAGNOSTIC), set())

    def test_known_outside_support_case_distinguishes_eligibility(self):
        # Deliberately selected after inspecting the diagnostic cohort.
        # Keep this regression case out of the independent pair counts.
        sc = Scene(10302, method="active", load_ticks=2, advice="retest")
        for key, expected, tests in (("active", "unknown", 0), ("authored", "success", 1)):
            with self.subTest(key=key):
                data = self.candidates[key]
                row = trial(self.store, "known." + key, sc, data)
                trace = replay.verify(self.store, row, sc, data)
                self.assertEqual(row["result"], expected)
                self.assertEqual(
                    sum(e["op"] == "test_direction" for e in trace["events"]), tests
                )
