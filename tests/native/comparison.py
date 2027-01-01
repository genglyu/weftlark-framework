"""Exercise paired comparisons on an offline history of record sorting rules."""

import sys
import tempfile
import unittest
from pathlib import Path

from weftlark.learning import ComparedHistory, History, decide, identity
from weftlark.lock import BEHAVIOR, OPTIONAL, Archive, Refusal, canonical

SCOPE = dict(subject="sorter", world="simulation", domain=b"integer keys")
CONFIG = dict(
    v="0.2",
    op="configure",
    resource="records",
    profile="batch.1",
    skill="sort",
    revision="1",
    criterion="order.1",
    mode="index",
    frame="buffer",
    clock="mono",
    context="batch",
    epoch=1,
    floor=0,
    tick_ns="1",
    ttl_ns="10",
    inputs=[],
    axes=[dict(name="slot", unit="index", min=0, max=9, max_step=9, initial=0)],
)


def fact(grade="pass", **times):
    return dict(grade=grade, start="1", sample="2", ready="3", end="4") | times


class Comparisons(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.archive = Archive(Path(temp.name))
        self.approved = {}
        self.h = self.reopen()
        self.behavior = {k: None if k in OPTIONAL else k.encode() for k in BEHAVIOR}
        self.behavior["memory"] = b"lexicographic keys"
        self.base = self.archive.publish(CONFIG, self.behavior)
        self.child = self.candidate(b"numeric keys")
        self.first = self.h.append(
            self.h.packet("seed", self.base, previous=None, actor="owner", reason=b"start")
        )
        self.holdout = self.archive.put(b"mixed key lengths")
        self.seen = self.archive.put(b"duplicate keys")
        self.plan = dict(
            comparison="1",
            criteria=self.archive.put(b"Sort numerically, keep all rows and preserve ties."),
            groups={
                self.holdout: dict(
                    kind="holdout", checks={"ordered": "gain"}, limits={"reads": "4"}
                ),
                self.seen: dict(
                    kind="regression", checks={"complete": "must", "stable": "keep"}, limits={}
                ),
            },
        )
        self.approved[self.first] = identity(self.plan)

    def reopen(self, plan_for=None):
        return ComparedHistory(
            Archive(self.archive.root), CHECKER, plan_for=plan_for or self.approved.get, **SCOPE
        )

    def candidate(self, memory):
        return self.archive.publish(
            CONFIG, self.behavior | {"memory": memory}, parent=self.base
        )

    def side(self, run, checks, **costs):
        facts = {k: fact(v) if v in ("pass", "fail") else v for k, v in checks.items()}
        record = dict(run=run, checks=facts, costs=costs)
        return record | {"evidence": self.h.store(record)}

    def ordering(self, run, ordered="pass"):
        return dict(
            before=self.side(run + ".old", {"ordered": "fail"}, reads="4"),
            after=self.side(run + ".new", {"ordered": ordered}, reads="3"),
        )

    def ties(self, run, stable="pass"):
        return dict(
            before=self.side(run + ".old", {"complete": "pass", "stable": "pass"}),
            after=self.side(run + ".new", {"complete": "pass", "stable": stable}),
        )

    def proposal(self, *, ordered="pass", stable="pass", finding="pass"):
        practice = dict(
            group=self.seen, run="learn", evidence=self.archive.put(b"practice log")
        )
        return self.reviewed(
            self.child,
            self.holdout,
            method=b"cache numeric keys",
            practice=[practice],
            groups={
                self.holdout: self.ordering("mixed", ordered),
                self.seen: self.ties("ties", stable),
            },
            finding=finding,
        )

    def reviewed(self, candidate, holdout, *, method, practice, groups, finding="pass"):
        change = self.h.propose(
            self.first,
            candidate,
            part="memory",
            author="learner",
            method=method,
            practice=practice,
            plan=canonical(self.plan),
            holdout=[holdout],
        )
        pair = groups[holdout]
        trial = dict(
            group=holdout,
            before={k: pair["before"][k] for k in ("run", "evidence")},
            after={k: pair["after"][k] for k in ("run", "evidence")},
            finding=finding,
        )
        review = self.h.review(
            change,
            reviewer="inspector",
            report=canonical(dict(comparison="1", change=change, groups=groups)),
            trials=[trial],
        )
        return self.h.packet(
            "promote",
            candidate,
            previous=self.first,
            review=review,
            actor="owner",
            reason=b"numeric order",
        )

    def assert_unchanged(self):
        self.assertEqual(self.reopen().history(), [self.h.get(self.first)])

    def test_promote_restart_and_rollback(self):
        packet = self.proposal()
        second = self.reopen().append(packet)
        self.assertEqual(second, identity(packet["selection"]))
        history = self.reopen()
        selected = history.resolve(second, evidence=b"integers", assess=lambda *_: "pass")
        self.assertEqual(selected, self.child)
        self.approved.clear()
        third = history.append(
            history.packet(
                "rollback", self.base, previous=second, actor="owner", reason=b"back"
            )
        )
        choices = self.reopen().history()
        self.assertEqual([identity(s) for s in choices], [self.first, second, third])
        self.assertEqual([s["release_id"] for s in choices], [self.base, self.child, self.base])
        self.approved[self.first] = identity(self.plan)
        with self.assertRaisesRegex(Refusal, "stale_selection"):
            self.reopen().append(packet)

    def test_plain_history_cannot_bypass_comparison(self):
        plain = History(Archive(self.archive.root), CHECKER, **SCOPE)
        packet = self.proposal(stable="fail")
        with self.assertRaisesRegex(Refusal, "wrong_profile"):
            plain.append(packet)
        with self.assertRaisesRegex(Refusal, "wrong_profile"):
            plain.resolve(self.first, evidence=b"integers", assess=lambda *_: "pass")
        self.assert_unchanged()

    def test_promotion_requires_review(self):
        packet = self.h.packet(
            "promote", self.child, previous=self.first, actor="owner", reason=b"no review"
        )
        with self.assertRaisesRegex(Refusal, "invalid_learning"):
            self.h.append(packet)
        self.assert_unchanged()

    def test_decide_reports_a_missing_selection(self):
        packet = self.proposal()
        del packet["selection"]
        with self.assertRaisesRegex(Refusal, "invalid_learning"):
            decide(CHECKER, packet)

    def test_feedback_informs_a_new_comparison_without_publishing(self):
        failed = self.proposal(ordered="fail", finding="fail")
        feedback = self.h.feedback(failed)
        self.assertEqual(set(feedback), {"error", "groups"})
        self.assertEqual(feedback["error"], "regression")
        self.assertEqual(feedback["groups"][self.holdout]["checks"], {"ordered": "fail"})
        self.assertEqual(feedback["groups"][self.seen]["finding"], "pass")
        self.assert_unchanged()

        old_report = self.h.get(failed["review"]["report"])
        trial = failed["review"]["trials"][0]
        practice = failed["change"]["practice"] + [dict(group=trial["group"], **trial["after"])]
        method = canonical(dict(source=failed["selection"]["review"], feedback=feedback))
        revised = self.candidate(b"compare full signed integers")

        def retry(holdout, groups):
            return self.reviewed(
                revised, holdout, method=method, practice=practice, groups=groups
            )

        # Even a fresh run cannot turn a practice condition back into a holdout.
        known = {self.holdout: self.ordering("retry.mixed"), self.seen: self.ties("retry.ties")}
        invalid = {"error": "invalid_split", "groups": None}
        self.assertEqual(self.h.feedback(retry(self.holdout, known)), invalid)

        unseen = self.archive.put(b"negative keys")
        rules = self.plan["groups"]
        rules[unseen] = rules[self.holdout]
        rules[self.holdout] = rules[self.holdout] | {"kind": "regression"}
        self.approved[self.first] = identity(self.plan)
        groups = {
            self.holdout: self.ordering("second.mixed"),
            self.seen: self.ties("second.ties"),
            unseen: self.ordering("second.negative"),
        }
        reused = groups | {self.holdout: old_report["groups"][self.holdout]}
        self.assertEqual(self.h.feedback(retry(unseen, reused)), invalid)

        fresh = retry(unseen, groups)
        result = self.h.feedback(fresh)
        self.assertEqual(set(result), {"error", "groups"})
        self.assertIsNone(result["error"])
        self.assertEqual(
            {key: g["finding"] for key, g in result["groups"].items()},
            dict.fromkeys(rules, "pass"),
        )
        self.assert_unchanged()
        pin = self.approved.pop(self.first)
        with self.assertRaisesRegex(Refusal, "wrong_plan"):
            self.h.append(fresh)
        self.assert_unchanged()
        self.approved[self.first] = pin
        self.assertEqual(self.reopen().append(fresh), identity(fresh["selection"]))
        self.assertEqual(self.reopen().get(failed["review"]["report"]), old_report)
        with self.assertRaisesRegex(Refusal, "stale_selection"):
            self.h.feedback(fresh)

    def assert_required_original(self, packet, ref, *, feedback=None):
        raw = self.archive.read(ref)
        (self.archive.root / ref).unlink()
        try:
            if feedback is not None:
                self.assertEqual(self.reopen().feedback(packet), feedback)
            with self.assertRaises(FileNotFoundError) as error:
                self.reopen().append(packet)
            self.assertEqual(Path(error.exception.filename), self.archive.root / ref)
            self.assert_unchanged()
        finally:
            self.archive.put(raw)

    def test_publication_needs_baseline_and_learning_originals(self):
        packet = self.proposal()
        feedback = self.h.feedback(packet)
        self.assertIsNone(feedback["error"])
        old_memory = packet["base"]["artifacts"]["memory"]
        self.assertNotIn(old_memory, packet["candidate"]["artifacts"].values())
        refs = {
            "base": self.base,
            "base memory": old_memory,
            "practice": packet["change"]["practice"][0]["evidence"],
            "method": packet["change"]["method"],
        }
        for name, ref in refs.items():
            with self.subTest(original=name):
                self.assert_required_original(packet, ref, feedback=feedback)
        self.assertEqual(self.reopen().append(packet), identity(packet["selection"]))

    def test_all_originals_required_at_publication(self):
        packet = self.proposal()
        report = self.h.get(packet["review"]["report"])
        refs = {"criteria": self.plan["criteria"]}
        for pair in report["groups"].values():
            for side in pair.values():
                refs[side["run"]] = side["evidence"]
        for name, ref in refs.items():
            with self.subTest(original=name):
                self.assert_required_original(packet, ref)
        self.assertEqual(self.reopen().append(packet), identity(packet["selection"]))

    def test_changed_regression_original(self):
        packet = self.proposal()
        report = self.h.get(packet["review"]["report"])
        ref = report["groups"][self.seen]["after"]["evidence"]
        (self.archive.root / ref).write_bytes(b"replacement")
        with self.assertRaisesRegex(Refusal, "artifact_mismatch"):
            self.h.append(packet)
        self.assert_unchanged()

    def test_regression_blocks_an_improved_holdout(self):
        for stable, reason in (("fail", "regression"), (None, "insufficient_evidence")):
            with self.subTest(stable=stable):
                packet = self.proposal(stable=stable)
                with self.assertRaisesRegex(Refusal, reason):
                    self.h.append(packet)
                self.assert_unchanged()
                review = self.reopen().get(packet["selection"]["review"])
                self.assertEqual(review, packet["review"])

    def test_unproved_gain(self):
        for result in (None, "skipped", fact(ready="5")):
            for finding, reason in (
                ("pass", "wrong_finding"),
                ("unknown", "insufficient_evidence"),
            ):
                with self.subTest(result=result, finding=finding):
                    packet = self.proposal(ordered=result, finding=finding)
                    with self.assertRaisesRegex(Refusal, reason):
                        self.h.append(packet)
                    self.assert_unchanged()

    def test_substituted_plan_rejected_before_comparison(self):
        self.plan["groups"][self.holdout]["limits"]["reads"] = "40"
        packet = self.proposal(stable="fail")
        with self.assertRaisesRegex(Refusal, "wrong_plan"):
            self.h.append(packet)
        self.assert_unchanged()

    def test_authorization_rechecked_before_publication(self):
        packet = self.proposal()
        other = self.h.store(self.plan | {"criteria": self.archive.put(b"allow lost rows")})

        def replace(parent):
            self.assertEqual(parent, self.first)
            approved = self.approved[parent]
            self.approved[parent] = other
            return approved

        with self.assertRaisesRegex(Refusal, "wrong_plan"):
            self.reopen(replace).append(packet)
        self.assert_unchanged()


if __name__ == "__main__":
    CHECKER = Path(sys.argv.pop(1)).resolve(strict=True)
    unittest.main()
