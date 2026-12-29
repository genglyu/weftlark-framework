"""Decision authority, observability, fresh prefixes and paired accounting."""

import subprocess
import tempfile
import unittest
from dataclasses import asdict
from unittest.mock import patch

from examples.authoring import judge
from examples.codex_lab.guard import (
    audit,
    backup,
    brief,
    deadline,
    decisions,
    design,
    gentle,
    inspection,
    latency,
    mixed,
    motion,
    probe,
    repair,
    sandbox,
    scores,
    transient,
)
from weftlark.lock import Refusal, parse


class Review(unittest.TestCase):
    def test_reviewed_interfaces_on_rest_and_small_single_axis_moves(self):
        with sandbox.group() as workers:
            for goal in ([0, 0], [4, -3], [-100, 0], [0, 100], [15000, -15000]):
                plan = [[10 * round(g / 10) for g in goal]] * 20
                for i in range(20):
                    q = [[0, 0]] * (i + 1)
                    query = sandbox.packet(goal, plan, q)
                    for proc in workers.values():
                        reply = sandbox.call(proc, query)
                        if goal == [0, 0]:
                            self.assertEqual(reply[:2], [False, False])

    def test_same_request_except_for_ticket(self):
        jobs = [brief.request(slot)[0] for slot in brief.TRIALS]
        self.assertEqual(len({j.ticket for j in jobs}), 3)
        self.assertEqual(len({j.prompt.replace(j.ticket.encode(), b"X") for j in jobs}), 1)
        self.assertTrue(all(j.images == () for j in jobs))

    def test_unreviewed_correction_cannot_run(self):
        with (
            patch.object(repair, "fixed", return_value=b"pass"),
            self.assertRaisesRegex(Refusal, "unreviewed_design"),
        ):
            sandbox.source("a1")
        with self.assertRaisesRegex(Refusal, "invalid_correction"):
            repair.changed("a", dict(old="return", new="pass"))

    def test_unmodified_failure_and_cli_correction(self):
        goal = [10000, -8000]
        schedule = [[1000, -1200]] * 16 + [goal] * 4
        p = sandbox.packet(goal, schedule, [[0, 0], [160, -180]])
        with sandbox.start("a1") as proc:
            self.assertEqual(sandbox.call(proc, p)[:2], sandbox.call(proc, p)[:2])
        # Capture this expected failure so it does not look like a success
        # or an unrelated failing test in the combined script.
        start = subprocess.Popen
        with (
            tempfile.TemporaryFile() as diagnostics,
            patch.object(
                sandbox.subprocess,
                "Popen",
                side_effect=lambda *a, **kw: start(*a, **kw, stderr=diagnostics),
            ),
        ):
            with self.assertRaisesRegex(Refusal, "monitor_closed"), sandbox.start("a") as proc:
                first = sandbox.packet(goal, schedule, [[0, 0]])
                self.assertEqual(sandbox.call(proc, first)[:2], [False, False])
                sandbox.call(proc, p)
            diagnostics.seek(0)
            self.assertIn(
                repair.DIAGNOSTICS["a"].split(". ", 1)[1], diagnostics.read().decode()
            )

    def test_no_unseen_values_in_packets(self):
        samples = [[0, 0]] * 17 + [[310, 0], [440, 0], [910, 0]]
        sent = []

        def collect(proc, query):
            sent.append(parse(query))
            return [False, False, 0]

        schedule = [[0, 0]] * 20
        with patch.object(sandbox, "call", collect):
            decisions.observe({"a1": None}, [0, 0], schedule, samples)
        self.assertEqual(len(sent), 18)
        for i, payload in enumerate(sent):
            self.assertEqual(payload, [[0, 0], schedule, samples[: i + 1]])

    def test_invalid_or_late_sample(self):
        for reading in ([[1, 0]], [[0, 0], [0, 13]], [[0, 0]] * 21, [[0, 0], [0, 32010]]):
            with self.assertRaises(Refusal):
                sandbox.packet([111, 110], [[0, 0]] * 20, reading)


class Eligibility(unittest.TestCase):
    def test_confirmation_keeps_hard_stop_and_does_not_count_the_same_alarm_twice(self):
        sample = dict(
            exits={"separate": {"tick": 17, "practice": True}},
            answers={"a1": [[False, False] for _ in range(18)]},
        )
        flags = sample["answers"]["a1"]
        flags[7] = [True, True]
        flags[9] = [True, False]
        self.assertEqual(transient.confirmed("a1", sample), (17, False))
        flags[10] = [True, True]
        self.assertEqual(transient.confirmed("a1", sample), (10, True))
        self.assertEqual(transient.confirmed("separate", sample), (17, True))

    def test_injected_measurement_does_not_persist(self):
        case = next(design.cases())
        normal = {"reference": {"q": [[0, 0], [20, 20], [30, 30]]}}
        shifted = {"reference": {"q": [[0, 0], [70, 0], [130, 50]]}}
        with transient.glitch(normal, shifted, 1):
            self.assertEqual(motion.offsets(case)[:3], [[0, 0], [50, -20], [0, 0]])
        self.assertEqual(motion.offsets(case), [[0, 0]] * 20)

    def test_stale_refit_votes_are_not_latched(self):
        q = [[0, 0]] * 20
        ans = {"a1": [[False, True]] * 7 + [[True, False]] + [[False, True]] * 12}
        decision, same = decisions.select("a1", [0, 0], q, ans)
        self.assertEqual(decision, decisions.Exit(7, "monitor", False))
        self.assertTrue(same)
        ans["a1"][10] = [True, False]
        self.assertEqual(decision, decisions.select("a1", [0, 0], q, ans)[0])

    def test_never_stops_cannot_override_the_host(self):
        for i, point, reason in (
            (3, None, "no_state"),
            (6, [-32010, 0], "travel"),
            (17, [0, -310], "unsettled"),
        ):
            q = [[0, 0]] * i + [point]
            end, _ = decisions.select("a1", [0, 0], q, {"a1": [[False, False]] * len(q)})
            self.assertEqual(end, decisions.Exit(i, reason, False))
        for invalid in (None, [0, 1], [True], [True, False, False]):
            with self.assertRaises(Refusal):
                decisions.decide("a1", [0, 0], [[0, 0]], invalid)

    def test_same_warning_different_actions(self):
        q = [[0, 0]] * 19 + [[0, 150]]
        a, _ = decisions.select("separate", [0, 0], q, {})
        b, _ = decisions.select("projection", [0, 0], q, {})
        self.assertEqual(a, decisions.Exit(20, None, True))
        self.assertEqual(b, decisions.Exit(19, "last_projection", True))

    def test_liability_at_the_current_sample_is_already_late(self):
        base = [([0, 0], [0, 0])] * 16
        trial = base + [([0, 0], [0, 4001])] + base[:3]
        self.assertEqual(audit.actual_fail(trial, [0, 0]), 17)
        self.assertEqual(motion.outcome(judge.grade(base, [0, 0])), "unknown")
        self.assertEqual(motion.outcome(judge.grade(trial[:17], [0, 0])), "failure")
        self.assertEqual(motion.violation(base + base[:3] + [trial[16]], [0, 0]), 20)

    def test_compare_all_exit_causes(self):
        for t in (17, 18, 19):
            for x in (0, 150, 200, 300, -300, -310):
                q = [[0, 0]] * 20
                q[t] = [x, 0]
                n = t + 1 if abs(x) > 300 else 20
                ans = {
                    slot: [[k == 13, k == 17] for k in range(n)] for slot in sandbox.CONTENDERS
                }
                found = audit.rule_results([0, 0], q, ans)
                for name in decisions.RULES:
                    end, final = decisions.select(name, [0, 0], q, ans)
                    self.assertEqual(asdict(end) | dict(equal=final), found[name])


class Study(unittest.TestCase):
    def test_inspection_regrades_early_exit_and_unseen_failure(self):
        exact = [([300, -300], [4000, -4000])] * 20
        self.assertEqual(inspection.grade(exact, [0, 0]), ("success", None))
        self.assertEqual(inspection.grade(exact[:-1], [0, 0]), ("unknown", None))
        exact[-1] = ([0, 0], [0, -4001])
        self.assertEqual(inspection.grade(exact, [0, 0]), ("failure", 20))
        self.assertEqual(inspection.classify(20, 20), "miss")
        self.assertEqual(inspection.classify(19, 20), "early")
        with self.assertRaises(ValueError):
            inspection.grade([([0.0, float("nan")], [0, 0])], [0, 0])

    def test_opportunity_depends_on_handover_time_not_alarm_severity(self):
        for delay in (1, 2, 4):
            last = 17 - 2 - delay
            self.assertTrue(deadline.adjudicate(dict(reason="monitor", tick=last), delay))
            self.assertFalse(deadline.adjudicate(dict(reason="monitor", tick=last + 1), delay))
            for why in ("unsettled", "no_state", "travel"):
                self.assertTrue(deadline.adjudicate(dict(reason=why, tick=17), delay))
        with self.assertRaises(Refusal):
            deadline.adjudicate(dict(reason="monitor", tick=0), 0)
        extra = [c for sdk in design.SDKS for c in deadline.cases(sdk)]
        self.assertEqual(len(set(extra)), 1560)
        self.assertEqual(sum(c.force is not None for c in extra), 1440)
        used = (*mixed.GOALS, *design.FIRST, *design.LATER)
        self.assertTrue(set(deadline.GOALS).isdisjoint(used))

    def test_failed_small_check_leaves_three_tasks_unexecuted(self):
        c = next(design.cases())
        rows = [(c, {"exits": {"c": dict(practice=True, tick=20)}})]
        result = gentle.assess(rows, {}, {c.block: None}, "c", "on_practice")
        self.assertEqual(result["not_run"], 3)
        self.assertEqual(result["total_cost"], 1)
        self.assertEqual(result["success"], 0)

    def test_diagnostic_cost_and_observation(self):
        c = next(design.cases())
        accepted = dict(
            commands=20, receipts=20, scene={"fault": "none"}, result="success", asks=[]
        )
        original = dict(u=[1000, -1000], q=[[10, -20], [40, -60]])
        reading = dict(u=[-2000, 2000], q=[[-20, 40], [-80, 120]])
        self.assertTrue(probe.confirm(original, reading))
        reading["q"][1][0] = -100
        self.assertFalse(probe.confirm(original, reading))
        record = {c.block: dict(cost=7, old=[accepted] * 3, new=[accepted] * 3)}
        rows = [(c, {"exits": {"b": dict(practice=False, tick=11)}})]
        for same, mode, expected in (
            (True, "on_practice", 0),
            (True, "on_either", 1),
            (False, "on_either", 7),
        ):
            result = probe.assess(rows, record, {c.block: same}, "b", mode)
            self.assertEqual(result["total_cost"], expected)

    def test_stress_cases_use_new_goals_and_existing_later_pairs(self):
        extra = [case for sdk in design.SDKS for case in mixed.cases(sdk)]
        self.assertEqual(len(set(extra)), 2700)
        self.assertEqual(len({c.block for c in extra}), 100)
        self.assertLess({c.block for c in extra}, {c.block for c in design.cases()})
        self.assertFalse(set(mixed.GOALS) & set(design.FIRST + design.LATER))
        for i in range(0, len(extra), 9):
            control = extra[i]
            self.assertIsNone(control.force)
            for c in extra[i + 1 : i + 9]:
                self.assertEqual(c.block, control.block)
                self.assertEqual(c.goal, control.goal)
                self.assertIn(c.force[0], (4, 14))
                self.assertIn(abs(c.force[2]), (3, 12))

    def test_latency_covers_all_cases_including_misses(self):
        counts = latency.distribution([100] * 98 + [5000001, 50000001])
        self.assertEqual(counts["p50_ns"], 100)
        self.assertEqual(counts["p99_ns"], 5000001)
        self.assertEqual(counts["over_5ms"], 2)
        self.assertEqual(counts["over_50ms"], 1)

    def test_blocks_and_denominators(self):
        samples = list(design.cases())
        self.assertEqual(len(set(samples)), 1260)
        self.assertEqual(len({c.block for c in samples}), 220)
        self.assertFalse(set(design.FIRST) & set(design.LATER))
        for sdk, tables in design.memories().items():
            for i, table in enumerate(tables):
                c = design.Case(sdk, i, 0, (14985, -14825))
                self.assertEqual(decisions.commands(table, c.goal), audit.scheduled(c, table))

    def test_lost_coverage_counts_against_practice(self):
        c = next(design.cases())
        passed = dict(
            commands=20, receipts=20, scene={"fault": "none"}, result="success", asks=[]
        )
        failed = passed | dict(result="failure")
        old = [passed, failed, passed]
        trials = {c.block: dict(cost=9, old=old, new=[])}
        later = scores.next_tasks([(c, {})], trials, "always")
        self.assertEqual((later["abstained"], later["lost"], later["cost"]), (3, 2, 9))
        self.assertEqual(later["success"], 0)
        trials[c.block]["old"][1] = failed | dict(result="unknown")
        with self.assertRaisesRegex(Refusal, "unresolved_reference"):
            scores.next_tasks([(c, {})], trials, "never")

    def test_servo_limits_and_no_unissued_step(self):
        with self.assertRaises(Refusal):
            backup.command([0, 0], [[0, 0]], [[0, 0]])
        for sign in (1, -1):
            writes = [[sign * 18000] * 2] * 17
            updated = backup.command([-15000 * sign] * 2, [[0, 0]] * 18, writes)
            self.assertEqual(updated, [0, 0])
