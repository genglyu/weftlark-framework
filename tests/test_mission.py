"""Offline checks at the boundary between member, group, job and site disposition."""

import unittest
from dataclasses import replace

from examples.swarm.audit import audit
from examples.swarm.cell import lineup, survey
from examples.swarm.ring import JOBS, ROUNDS, Blocked, Setup, Station, simulate
from weftlark.lock import Refusal
from weftlark.mission import Book, Finding, joint_result


class MissionTest(unittest.TestCase):
    def setUp(self):
        self.plan = replace(lineup(), start=1, deadline=50)
        self.live = {self.plan.pin}
        self.book = Book("site", "cell.clock", lambda m: m.pin in self.live)
        self.r = self.book.reserve(self.plan, 1)

    def evidence(self, name="A.base", t=2, grade="pass"):
        return Finding(self.r.pin, name, self.r.parts[name].assessor, t, t, grade)

    def leaves(self):
        for name, part in self.r.parts.items():
            if part.lane:
                self.book.record(self.r, self.evidence(name), 2)

    def test_complete_members_do_not_entail_group_or_lot(self):
        self.leaves()
        self.assertEqual(self.r.outcome("feed"), "unknown")
        for group in self.plan.root.children:
            self.book.record(self.r, self.evidence(group.name, 3), 3)
            self.assertEqual(self.r.outcome(group.name), "pass")
        self.assertEqual(self.r.outcome(), "unknown")
        self.book.record(self.r, self.evidence("line", 4), 4)
        self.assertEqual(self.r.outcome(), "pass")
        self.assertEqual(self.book.owner_of("exchange"), self.r.pin)

    def test_missing_child_is_not_a_pass(self):
        with self.assertRaisesRegex(Refusal, "child_not_verified"):
            self.book.record(self.r, self.evidence("feed"), 2)

    def test_joint_evidence_cannot_predate_delivery(self):
        self.book.record(self.r, self.evidence(), 2)
        self.book.record(self.r, replace(self.evidence("B.base"), received=3), 3)
        with self.assertRaisesRegex(Refusal, "child_not_verified"):
            self.book.record(self.r, self.evidence("feed"), 3)

    def test_repeat_conflict_retires(self):
        f = self.evidence()
        self.book.record(self.r, f, 2)
        self.book.record(self.r, f, 3)
        self.assertEqual(len(self.r.findings), 1)
        with self.assertRaisesRegex(ValueError, "conflicting"):
            self.book.record(self.r, replace(f, result="fail"), 3)
        self.assertFalse(self.book.current(self.r, 4))
        self.assertEqual(self.r.outcome(f.part), "unknown")

    def test_result_and_clearance_are_independent(self):
        self.book.record(self.r, self.evidence(grade="fail"), 2)
        self.assertFalse(self.book.current(self.r, 2))
        self.book.release(self.r, survey(self.r, 52), 52)
        self.assertEqual(self.r.outcome(), "fail")
        self.assertIsNone(self.book.owner_of("exchange"))

    def test_no_timeout_release_and_no_old_generation(self):
        self.assertTrue(self.book.current(self.r, 49))
        self.assertFalse(self.book.current(self.r, 50))
        self.assertTrue(all(self.book.owner_of(k) == self.r.pin for k in self.r.resources))
        self.book.release(self.r, survey(self.r, 51), 51)
        # Returning to the same behavior bytes cannot revive this incarnation.
        later = replace(self.plan, run="later", start=51, deadline=101)
        self.live.add(later.pin)
        with self.assertRaisesRegex(Refusal, "old_generation"):
            self.book.reserve(later, 51)
        new = replace(later, generation=2)
        self.live.add(new.pin)
        b = self.book.reserve(new, 52)
        with self.assertRaisesRegex(Refusal, "wrong_scope"):
            self.book.record(b, self.evidence(t=53), 53)
        self.book.retire(b, 54)
        with self.assertRaisesRegex(Refusal, "wrong_survey"):
            self.book.release(b, survey(self.r, 55), 55)

    def test_no_auto_reactivation(self):
        self.live.clear()
        self.assertFalse(self.book.current(self.r, 5))
        self.live.add(self.r.pin)
        self.assertFalse(self.book.current(self.r, 6))
        self.assertTrue(self.book.owner_of("A.base"))

    def test_independent_approval_must_be_true(self):
        for verdict in (False, None, 1, "yes"):
            with (
                self.subTest(verdict=verdict),
                self.assertRaisesRegex(Refusal, "not_qualified"),
            ):
                Book("site", "cell.clock", lambda m, v=verdict: v).reserve(self.plan, 1)

    def test_check_failure_latches(self):
        def broken(m):
            if self.live:
                return True
            raise RuntimeError("authority unavailable")

        other = Book("site", "cell.clock", broken)
        r = other.reserve(self.plan, 1)
        self.live.clear()
        with self.assertRaises(RuntimeError):
            other.current(r, 2)
        self.live.add(self.r.pin)
        self.assertFalse(other.current(r, 3))

    def test_wrong_source_time_or_scope(self):
        for change in (
            dict(by="A"),
            dict(pin="foreign"),
            dict(sampled=0),
            dict(received=4),
            dict(received=True),
            dict(result=True),
        ):
            with self.subTest(change=change), self.assertRaises(Refusal):
                self.book.record(self.r, replace(self.evidence(), **change), 3)
        self.assertEqual(dict(self.r.findings), {})

    def test_applicability_check_observes_the_current_map_and_roster(self):
        state = {"map": self.plan.map_version, "crew": self.plan.root}
        b = Book(
            "site",
            "cell.clock",
            lambda m: m.map_version == state["map"] and m.root == state["crew"],
        )
        r = b.reserve(self.plan, 1)
        state["map"] = "replacement"
        self.assertFalse(b.current(r, 2))
        state["map"] = self.plan.map_version
        self.assertFalse(b.current(r, 3))
        b.release(r, survey(r, 4), 4)
        r = b.reserve(replace(self.plan, generation=2), 5)
        state["crew"] = replace(self.plan.root, selection="shift.2")
        self.assertFalse(b.current(r, 6))
        self.assertTrue(all(b.owner_of(k) == r.pin for k in r.resources))

    def test_result_composition_does_not_count_votes(self):
        self.assertEqual(joint_result("unknown", ["pass"] * 1000), "unknown")
        self.assertEqual(joint_result("pass", ["pass"] * 1000 + ["unknown"]), "unknown")
        self.assertEqual(joint_result("unknown", ["pass", "fail"]), "fail")
        with self.assertRaisesRegex(Refusal, "wrong_result"):
            joint_result("pass", ["acknowledged"])

    def test_survey_requires_retirement_and_exact_coverage(self):
        p = survey(self.r, 5)
        with self.assertRaisesRegex(Refusal, "not_retired"):
            self.book.release(self.r, p, 5)
        self.book.retire(self.r, 5)
        for change in (
            dict(stopped=False),
            dict(stopped=1),
            dict(retired=self.r.lanes - {"C.arm"}),
            dict(cleared=self.r.resources - {"exchange"}),
            dict(by="fleet"),
            dict(sampled=5),
            dict(received=8),
            dict(pin="other"),
        ):
            with self.subTest(change=change), self.assertRaises(Refusal):
                self.book.release(self.r, replace(survey(self.r, 6), **change), 7)
            self.assertTrue(all(self.book.owner_of(k) == self.r.pin for k in self.r.resources))
        self.book.release(self.r, survey(self.r, 7), 7)
        with self.assertRaises(Refusal):
            self.book.release(self.r, survey(self.r, 8), 8)

    def test_clock_rollback_rejected(self):
        self.assertTrue(self.book.current(self.r, 5))
        with self.assertRaisesRegex(Refusal, "clock_rollback"):
            self.book.current(self.r, 4)
        self.assertFalse(self.book.current(self.r, 6))
        self.assertEqual(self.book.owner_of("C.arm"), self.r.pin)

    def test_shared_crossing_and_atomic_failure(self):
        leaf = replace(self.plan.root.children[0].children[0], lane="Z.base", subject="Z")
        other = replace(
            self.plan, run="sibling", task="lot.8", root=leaf, shared=("loose", "exchange")
        )
        self.live.add(other.pin)
        with self.assertRaisesRegex(Refusal, "occupied"):
            self.book.reserve(other, 2)
        self.assertIsNone(self.book.owner_of("loose"))
        self.assertIsNone(self.book.owner_of("Z.base"))
        separate = replace(other, shared=("loose",))
        self.live.add(separate.pin)
        self.book.reserve(separate, 2)
        self.assertEqual(self.book.owner_of("Z.base"), separate.pin)
        with self.assertRaisesRegex(Refusal, "task_held"):
            self.book.reserve(replace(separate, generation=2), 3)

    def test_leaf_or_internal_and_unique_lanes(self):
        g = self.plan.root.children[0]
        a, b = g.children
        bad = (
            replace(g, lane="both"),
            replace(a, lane=""),
            replace(g, children=(a, a)),
            replace(g, children=(a, replace(b, lane=a.lane))),
            replace(a, assessor=a.subject),
            replace(a, lane="exchange"),
            replace(a, selection=""),
        )
        for root in bad:
            with self.subTest(root=root), self.assertRaises(Refusal):
                Book("site", "cell.clock", lambda m: True).reserve(
                    replace(self.plan, root=root), 1
                )

    def test_whole_contract_binding(self):
        g = self.plan.root.children[0]
        a, b = g.children
        changed = replace(g, children=(replace(a, selection="different-fit"), b))
        alt = replace(self.plan.root, children=(changed, *self.plan.root.children[1:]))
        for change in (
            dict(run="other"),
            dict(task="lot.8"),
            dict(generation=2),
            dict(map_version="same-name.new-sha"),
            dict(root=alt),
            dict(shared=("other",)),
            dict(policy="other"),
            dict(deadline=60),
        ):
            with self.subTest(change=change), self.assertRaisesRegex(Refusal, "not_qualified"):
                Book("site", "cell.clock", lambda m: m.pin in self.live).reserve(
                    replace(self.plan, **change), 1
                )


class AllocationTest(unittest.TestCase):
    def test_blocked_report_scope_and_delivery(self):
        s = Station(1, 4, "repeat")
        note = Blocked("repeat", 0, 1, 1, 3)
        for other in (
            replace(note, run="old"),
            replace(note, target=0),
            replace(note, gate=1),
            replace(note, slot=3),
        ):
            s.observe_block(other, 3)
            self.assertIsNotNone(s.next_job())
        s.observe_block(note, 2)
        self.assertIsNotNone(s.next_job())
        for tick in (3, 4):
            s.observe_block(note, tick)
            self.assertIsNone(s.next_job())

    def test_blocked_requests_can_starve_unrelated_work(self):
        no_signal = 0
        for lost in range(4):
            model = replace(Setup.create(4, 74100 + lost, "missing"), lost=lost)
            for delay in (None, 1, 3):
                events, cost = simulate(model, 2, feedback=delay)
                a = audit(model, 2, events, ROUNDS, JOBS)
                self.assertEqual(a["held"], 1)
                if delay is None:
                    no_signal += a["other"]
                else:
                    self.assertEqual(cost["blocked_reports"], 1)
                    self.assertEqual(a["other"], 0)
        self.assertEqual(no_signal, 14)

    def test_cluster_limit(self):
        m = Setup.create(16, 73100, "cluster")
        for radius, want in enumerate((36, 42, 48)):
            events, cost = simulate(m, radius)
            self.assertEqual(audit(m, radius, events, ROUNDS, JOBS)["completed"], want)
            self.assertEqual((events, cost), simulate(m, radius, reverse=True))

    def test_partition_remains_local(self):
        m = Setup.create(16, 73100, "partition")
        a, c = simulate(m, 1)
        b, d = simulate(m, 2)
        self.assertEqual(c, d)
        self.assertEqual([r["path"] for r in a], [r["path"] for r in b])
        self.assertTrue(all(e["site"] // 2 == e["inspector"] // 2 for e in b))

    def test_orphaned_gate_held_to_end(self):
        m = Setup.create(16, 73100, "missing")
        e, _ = simulate(m, 2)
        self.assertEqual(audit(m, 2, e, ROUNDS, JOBS)["held"], 1)
        held = next(q for q in e if q["held"])
        self.assertFalse(
            any(
                k["slot"] > held["slot"]
                and (k["inspector"] == held["inspector"] or k["gate"] == held["gate"])
                for k in e
            )
        )

    def test_distinct_receipts_do_not_resolve_overlap(self):
        m = Setup.create(4, 73100, "normal")
        e, _ = simulate(m, 0)
        a = next(r for r in e if r["site"] == 0)
        b = next(r for r in e if r["site"] == 1)
        b.update(slot=a["slot"], cleared=a["cleared"], wait=a["wait"])
        with self.assertRaisesRegex(Refusal, "overlap"):
            audit(m, 0, e, ROUNDS, JOBS)

    def test_external_roster_not_recreated_by_offer(self):
        s = Station(0, 16, "trial")
        with self.assertRaisesRegex(Refusal, "unreviewed_team"):
            s.execute(replace(s.next_job(), path=(0, 1, 2, 3)), 0, False)
        del s.approved[1]
        with self.assertRaisesRegex(Refusal, "unreviewed_team"):
            s.execute(replace(s.next_job(), path=(0, 1)), 0, False)

    def test_demand_scope_is_per_order_and_has_a_cost(self):
        m = Setup.create(16, 73100, "normal")
        e, c = simulate(m, "demand")
        self.assertEqual(c["hop_messages"], 0)
        self.assertEqual(audit(m, "demand", e, ROUNDS, JOBS)["completed"], 16 * JOBS)
        m = replace(m, disabled=frozenset({0, 1, 15}))
        e, c = simulate(m, "demand")
        self.assertEqual((e, c), simulate(m, "demand", reverse=True))
        audit(m, "demand", e, ROUNDS, JOBS)
        remote = [r for r in e if r["site"] == 0]
        self.assertTrue(remote)
        self.assertTrue(all(r["wait"] >= 2 and len(r["path"]) == 3 for r in remote))
