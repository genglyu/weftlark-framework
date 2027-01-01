"""Exercise actual local artifact storage, independent checks, restart and optional Git view."""

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from weftlark.learning import History, export_git
from weftlark.lock import BEHAVIOR, OPTIONAL, Archive, Refusal, digest, parse

ROOT = Path(__file__).resolve().parents[2]


class Choices(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.a = Archive(self.root / "objects")
        self.h = self.open_history()
        config = parse((ROOT / "protocol/profiles/runtime/lock-v1-cases.json").read_bytes())["sample"]["binding"][
            "configure"
        ]
        behavior = {k: None if k in OPTIONAL else k.encode() for k in BEHAVIOR}
        self.base = self.a.publish(config, behavior)
        self.child = self.a.publish(config, behavior | {"memory": b"slow"}, parent=self.base)
        seed = self.h.packet(
            "seed", self.base, previous=None, actor="operator", reason=b"start"
        )
        self.first = self.h.append(seed)

        def trace(key):
            return {"run": key, "evidence": self.a.put(key.encode())}

        self.change = self.h.propose(
            self.first,
            self.child,
            part="memory",
            author="provider",
            method=b"local-learning",
            practice=[{"group": digest(b"practice"), **trace("learn")}],
            plan=b"compare",
            holdout=[digest(b"heavy"), digest(b"normal")],
        )
        self.trials = [
            dict(
                group=digest(k.encode()),
                before=trace(k + ".1"),
                after=trace(k + ".2"),
                finding="pass",
            )
            for k in ("heavy", "normal")
        ]
        self.review = self.h.review(
            self.change, reviewer="inspector", report=b"scorecard", trials=self.trials
        )

    def open_history(self):
        return History(
            self.a, CHECKER, subject="dock", world="simulation", domain=b"corridor.1"
        )

    def proposal(self, review):
        return self.h.packet(
            "promote",
            self.child,
            previous=self.first,
            review=review,
            actor="operator",
            reason=b"fewer-requests",
        )

    def test_choice_and_rollback(self):
        old = self.proposal(self.review)
        second = self.h.append(old)
        with self.assertRaisesRegex(Refusal, "stale_selection"):
            self.open_history().append(old)
        third = self.h.append(
            self.h.packet(
                "rollback", self.base, previous=second, actor="operator", reason=b"back"
            )
        )
        expected = parse((ROOT / "protocol/profiles/learning/learning-v1-cases.json").read_bytes())["accepted"]
        self.assertEqual(expected, dict(seed=self.first, promote=second, rollback=third))
        self.assertEqual(
            [s["release_id"] for s in self.open_history().history()],
            [self.base, self.child, self.base],
        )
        with self.assertRaisesRegex(Refusal, "stale_selection"):
            self.h.append(self.proposal(self.review))

    @unittest.skipUnless(shutil.which("git"), "optional Git mirror")
    def test_failed_branch_retained_in_git_without_evidence(self):
        self.trials[1]["finding"] = "fail"
        failed = self.h.review(
            self.change, reviewer="inspector", report=b"regression", trials=self.trials
        )
        with self.assertRaisesRegex(Refusal, "regression"):
            self.h.append(self.proposal(failed))
        self.h.append(self.proposal(self.review))
        repo = self.root / "reviews.git"
        export_git(self.h, [self.review, failed], repo)

        def git(*args):
            return subprocess.check_output(["git", "-C", repo, *args], text=True)

        self.assertEqual(int(git("rev-list", "--first-parent", "--count", "selected")), 2)
        self.assertEqual(len(git("branch", "--list").splitlines()), 3)
        self.assertEqual(
            git("ls-tree", "--name-only", "selected").splitlines(),
            ["release.json", "selection.json"],
        )
        self.assertIn("fail", git("show", f"reviews/{failed}:review.json"))
        self.assertIn("memory", git("diff", "selected^1", "selected", "--", "release.json"))

    def test_domain_gate_before_staging(self):
        which = self.h.append(self.proposal(self.review))

        def assess(domain, evidence):
            self.assertEqual(domain, b"corridor.1")
            return evidence.decode()

        def resolve(evidence):
            return self.open_history().resolve(which, evidence=evidence, assess=assess)

        self.assertEqual(resolve(b"pass"), self.child)
        for value, code in [
            (None, "domain_unknown"),
            (b"unknown", "domain_unknown"),
            (b"fail", "outside_domain"),
            (b"1", "invalid_assessment"),
        ]:
            with self.assertRaisesRegex(Refusal, code):
                resolve(value)
        (self.a.root / digest(b"slow")).unlink()
        with self.assertRaises(FileNotFoundError):
            resolve(b"pass")

    def test_replaced_during_assessment(self):
        def race(domain, evidence):
            self.open_history().append(self.proposal(self.review))
            return "pass"

        with self.assertRaisesRegex(Refusal, "stale_selection"):
            self.h.resolve(self.first, evidence=b"current", assess=race)

    def test_missing_asset_prevents_promotion(self):
        packet = self.proposal(self.review)
        (self.a.root / digest(b"slow")).unlink()
        with self.assertRaises(FileNotFoundError):
            self.h.append(packet)
        self.assertEqual(len(self.h.history()), 1)


if __name__ == "__main__":
    CHECKER = Path(sys.argv.pop(1)).resolve(strict=True)
    unittest.main()
