"""Run the collective demo, audit its archive and exercise independent review gates."""

import csv
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from examples.collective import GATE, Axes, Learner, SimulatedApprovals, study
from weftlark.collective import CollectiveHistory, Contribution, common_base
from weftlark.industrial import IndustrialHistory
from weftlark.learning import History, identity
from weftlark.lock import Archive, Refusal, digest, parse


class Approval(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.book = SimulatedApprovals()
        self.cart = self.new("cart")
        self.h = self.cart.h
        self.current = self.h.history()[-1]
        self.seed = identity(self.current)
        self.old_request = identity(self.h.audit(self.current)["request"])
        self.scope = dict(
            subject="cart",
            world="simulation",
            domain=self.h.archive.read(self.h.scope["domain"]),
        )

    def new(self, name):
        return Learner(self.root, BIN, name, "mm", Axes((0,), (1,), (4,)), approvals=self.book)

    def local(self):
        return self.cart.candidate("practice", GATE, demonstration=("gate", [30]))[0]

    def resolve(self):
        return self.h.resolve(self.seed, evidence=b"now", assess=lambda *_: "pass")

    def test_no_implicit_approval(self):
        packet = self.local()
        ticket = self.h.request(packet)
        with self.assertRaisesRegex(Refusal, "approval_required"):
            self.h.append(packet)
        self.book.ledger[ticket] = self.book.ledger[self.old_request]
        with self.assertRaisesRegex(Refusal, "wrong_approval"):
            self.h.append(packet)
        for reviewer, verdict, error in (
            ("learner", "approve", "self_approval"),
            ("gauge", "approve", "self_approval"),
            ("external", "reject", "approval_denied"),
        ):
            self.book.simulate(self.h, ticket, reviewer, verdict)
            with self.assertRaisesRegex(Refusal, error):
                self.h.append(packet)
            self.assertEqual([self.current], self.h.history())
        self.book.simulate(self.h, ticket)
        self.assertEqual(self.h.append(packet), identity(packet["selection"]))
        with self.assertRaisesRegex(Refusal, "stale_selection"):
            self.h.append(packet)

    def test_rollback_has_own_request_and_needs_every_object(self):
        self.cart.accept(self.local())
        prev = identity(self.h.history()[-1])
        restore = self.h.packet(
            "rollback", self.cart.initial, previous=prev, actor="owner", reason=b"restore"
        )
        request = self.h.request(restore)
        self.assertNotEqual(request, self.old_request)
        self.book.ledger[request] = self.book.ledger[self.old_request]
        with self.assertRaisesRegex(Refusal, "wrong_approval"):
            self.h.append(restore)
        self.book.simulate(self.h, request)
        old = self.h.get(self.cart.initial)["artifacts"]["planner"]
        (self.h.archive.root / old).unlink()
        with self.assertRaises(FileNotFoundError):
            self.h.append(restore)
        self.assertEqual(identity(self.h.history()[-1]), prev)

    def test_withdrawal_blocks_reuse_and_keeps_audit(self):
        self.assertEqual(self.resolve(), self.cart.initial)
        audit = self.h.audit(self.current)
        self.book.ledger.clear()
        for read in (self.resolve, self.h.selected, self.h.share):
            with self.assertRaisesRegex(Refusal, "approval_required"):
                read()
        self.assertEqual(self.h.audit(self.current), audit)
        self.book.simulate(self.h, self.old_request, "substitute")
        with self.assertRaisesRegex(Refusal, "wrong_approval"):
            self.resolve()

    def test_withdrawal_during_review(self):
        packet = self.local()
        request = self.h.request(packet)
        self.book.simulate(self.h, request)
        self.h.lookup = lambda key: self.book.ledger.pop(key, None)
        with self.assertRaisesRegex(Refusal, "approval_revoked"):
            self.h.append(packet)
        self.assertEqual([self.current], self.h.history())

    def test_no_downgrade_or_change_of_policy(self):
        a = self.h.archive
        args = (a, self.h.checker, self.h.collective_checker)
        for other in (
            History(a, self.h.checker, **self.scope),
            CollectiveHistory(*args, **self.scope, part="planner", snapshot=self.cart.snapshot),
            IndustrialHistory(
                *args,
                **self.scope,
                snapshot=self.cart.snapshot,
                tree=self.h.tree,
                policy=b"weaker",
                lookup=self.book.ledger.get,
            ),
        ):
            with self.assertRaisesRegex(Refusal, "wrong_profile"):
                other.append(self.local())
            with self.assertRaisesRegex(Refusal, "wrong_profile"):
                other.resolve(self.seed, evidence=b"now", assess=lambda *_: "pass")
        with self.assertRaisesRegex(Refusal, "approval_required"):
            Learner(self.root, BIN, "AGV", "mm", self.cart.plant)
        self.assertEqual([self.current], self.h.history())

    def test_tree_and_current_calibration_must_match(self):
        tree = self.h.tree
        self.h.tree = self.h.archive.put(b"skip a leaf")
        with self.assertRaisesRegex(Refusal, "wrong_tree"):
            self.resolve()
        self.h.tree = tree
        self.cart.calibration = b"realigned"
        with self.assertRaisesRegex(Refusal, "wrong_context"):
            self.resolve()

    def test_lock_checks_binding_context_and_calibration(self):
        env = dict(
            adapter=self.cart.adapter,
            calibration=self.cart.calibration,
            scenario=b"fixture",
            plant=b"offset",
            runtime=b"fake",
            transport=b"local",
        )
        a = self.h.archive
        artifacts = {
            k: a.read(v) if v else None
            for k, v in self.h.get(self.cart.initial)["artifacts"].items()
        }
        for config, site, ok in (
            (self.cart.config, env, True),
            (self.cart.config | {"resource": "other"}, env, False),
            (self.cart.config | {"context": "other"}, env, False),
            (self.cart.config, env | {"calibration": b"other"}, False),
        ):
            pin = a.prepare(self.cart.initial, config, site, world="simulation", run="check")
            if ok:
                self.assertEqual(self.h.inspect(self.seed, pin, artifacts | site)["pin"], pin)
            else:
                with self.assertRaisesRegex(Refusal, "wrong_context"):
                    self.h.inspect(self.seed, pin, artifacts | site)

    def test_group_needs_every_current_member_approval(self):
        peer = self.new("peer")
        fleet = Learner(
            self.root,
            BIN,
            "group",
            "tick",
            Axes((0,), (1,), (0,)),
            roles={"a": self.cart, "b": peer},
            approvals=self.book,
        )
        choice = fleet.h.selected()
        partial = fleet.snapshot()
        del partial["members"][0]["selection"]["previous"]
        fleet.h.snapshot = lambda: partial
        with self.assertRaisesRegex(Refusal, "wrong_context"):
            fleet.h.selected()
        fleet.h.snapshot = fleet.snapshot
        del self.book.ledger[self.old_request]
        with self.assertRaisesRegex(Refusal, "approval_required"):
            fleet.h.selected()
        self.assertEqual(fleet.h.history()[-1], choice["selection"])
        self.assertEqual(peer.h.selected()["selection"]["release_id"], peer.initial)

    def test_peer_bundle_and_incomplete_graph(self):
        self.cart.accept(self.local())
        target = self.new("other")
        bundle = self.h.share()
        snapshot = self.h.selected()
        self.assertEqual(set(bundle.entries), {"gate"})
        self.assertNotIn(
            self.h.archive.read(snapshot["unit"]["local"]), bundle.entries.values()
        )
        with self.assertRaisesRegex(Refusal, "wrong_origin"):
            bundle.stage(
                target.archive, expected=digest(b"other"), relation="same", mapping=b"id"
            )
        with self.assertRaisesRegex(Refusal, "artifact_mismatch"):
            Contribution(bundle.origin, {"gate": b"other"}).stage(
                target.archive, expected=identity(snapshot), relation="same", mapping=b"id"
            )
        packet, pins = target.candidate("share", GATE, donor=self.cart)
        with self.assertRaisesRegex(Refusal, "wrong_origin"):
            target.h.request(packet)
        target.accept(packet, **pins)
        tips = [identity(target.h.history()[-1]), identity(snapshot["selection"])]
        with self.assertRaisesRegex(Refusal, "incomplete_history"):
            common_base([target.h], tips)
        self.assertEqual(common_base([self.h, target.h], tips)["selection"], tips[1])
        target.rollback(target.initial)
        tips[0] = identity(target.h.history()[-1])
        self.assertEqual(
            common_base([self.h, target.h], tips), dict(selection=None, portable={})
        )


class CollectiveAudit(unittest.TestCase):
    def test_all_branches(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "run"
            git = shutil.which("git")
            result = study(out, BIN, approvals=SimulatedApprovals(), git=bool(git))
            self.assertEqual(result["pairs"], 60)
            self.assertEqual(result["rejected_pairs"], 6)
            self.assertEqual(sum(result["choices"].values()), 21)
            self.assertEqual(len(result["simulated_approvals"]), 17)
            with (out / "pairs.csv").open() as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(
                {r["branch"] for r in rows if r["finding"] == "fail"}, {"native.copy"}
            )
            runs, bindings, events, joint, failures = set(), set(), 0, 0, 0
            for alias, reviews in result["reviews"].items():
                ctx = result["contexts"][alias]
                raw = Archive(out / ctx["subject"]).read
                for key in reviews:
                    review = parse(raw(key))
                    change = parse(raw(review["change"]))
                    failures += any(t["finding"] == "fail" for t in review["trials"])
                    refs = list(change["practice"])
                    for trial in review["trials"]:
                        refs.extend([trial["before"], trial["after"]])
                    for item in refs:
                        evidence = parse(raw(item["evidence"]))
                        trace = parse(raw(evidence["trace"]))
                        pin = trace["binding_id"]
                        binding = parse(raw(pin))
                        self.assertEqual(binding["release_id"], evidence["release_id"])
                        self.assertEqual(binding["run"], item["run"])
                        self.assertEqual(binding["configure"]["context"], identity(ctx))
                        self.assertEqual(trace["run"], item["run"])
                        self.assertEqual(
                            trace["tree"]["status"] == "complete", trace["gauge"]["passed"]
                        )
                        if ctx["members"]:
                            measurement = parse(raw(evidence["joint"]))
                            self.assertEqual(measurement["run"], item["run"])
                            self.assertTrue(all(measurement["followed_schedule"]))
                            self.assertEqual(
                                not measurement["overlap"] and measurement["on_time"],
                                trace["gauge"]["passed"],
                            )
                            joint += 1
                        else:
                            self.assertIsNone(evidence["joint"])
                        runs.add(item["run"])
                        bindings.add(pin)
                        events += len(trace["timeline"])
            self.assertEqual(
                (len(runs), len(bindings), events, joint, failures), (135, 135, 1314, 14, 2)
            )
            self.assertEqual((result["events"], result["runs"]), (events, len(runs)))
            if git:

                def query(*args):
                    return subprocess.check_output(
                        [git, "-C", out / "skills.git", *args], text=True
                    ).strip()

                self.assertEqual(len(result["refs"]), 21)
                self.assertEqual(int(query("rev-list", "--all", "--count")), 36)
                for alias, ctx in result["contexts"].items():
                    branch = "selected/" + identity(
                        {k: ctx[k] for k in ("subject", "world", "domain")}
                    )
                    self.assertEqual(
                        int(query("rev-list", "--first-parent", "--count", branch)),
                        result["choices"][alias],
                    )
                    names = query("ls-tree", "--name-only", branch).splitlines()
                    self.assertEqual(
                        "approval.json" in names, ctx["subject"] not in {"left", "right"}
                    )
                    self.assertNotIn("trace.json", names)


if __name__ == "__main__":
    BIN = Path(sys.argv.pop(1)).resolve(strict=True)
    unittest.main()
