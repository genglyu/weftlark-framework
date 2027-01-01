"""Round trip a real workspace via the independent packer and Rust checker."""

import base64
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from examples.authoring import bench, plan, policy, study
from weftlark import authoring, deliver
from weftlark.learning import History
from weftlark.lock import BEHAVIOR, OPTIONAL, Archive, Refusal, canonical, parse

ROOT = Path(__file__).resolve().parents[2]


class Workspace(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.room = self.base / "author"
        self.a = Archive(self.base / "objects")
        self.h = History(
            self.a, BIN / "weftlark-learn", subject="bench", world="simulation", domain=b"v1"
        )
        sample = parse((ROOT / "protocol/profiles/runtime/lock-v1-cases.json").read_bytes())["sample"]
        behavior = {k: None if k in OPTIONAL else k.encode() for k in BEHAVIOR}
        release = self.a.publish(sample["binding"]["configure"], behavior)
        self.parent = self.h.append(
            self.h.packet("seed", release, previous=None, actor="lab", reason=b"start")
        )
        self.args = dict(
            parent=self.parent,
            part="memory",
            format="test.v1",
            brief=b"settle",
            inputs={"robot_config/spec.json": b"{}", "perception/trial/1.bin": b"\x80"},
        )
        self.offer = authoring.export(self.h, self.room, **self.args)
        self.assertFalse(any((self.room / "tools").iterdir()))
        self.assertFalse(any((self.room / "skills").iterdir()))
        (self.room / "tools/helper.py").write_text("raise AssertionError('must not run')")
        (self.room / "tools/scratch").write_text("not submitted")
        (self.room / "knowledge/note").write_bytes(b"claim")
        (self.room / "skills/candidate").write_bytes(b"\x00\x01")
        self.msg = subprocess.check_output(
            [sys.executable, "-I", "-B", "deliver.py", "--tool", "helper.py", "--note", "note"],
            cwd=self.room,
            timeout=10,
        )

    def receive(self, **changes):
        args = dict(active_offer=self.offer, message=self.msg, max_bytes=8192, producer="lab.A")
        return authoring.receive(self.h, BIN / "weftlark-author", **(args | changes))

    def test_detached_import_and_repeat(self):
        shutil.rmtree(self.room)
        receipt = self.receive()
        self.assertEqual(receipt, self.receive())
        handoff = self.h.get(receipt)
        p = self.h.get(handoff["proposal"])
        self.assertEqual(self.offer, handoff["offer"])
        self.assertEqual(p["offer"], self.offer)
        self.assertEqual(set(p["tools"]), {"helper.py"})
        self.assertEqual(self.a.read(p["knowledge"]["note"]), b"claim")
        self.assertEqual(self.a.read(p["payload"]), b"\x00\x01")
        self.assertEqual(self.h.history(), [self.h.get(self.parent)])

    def test_explicit_reference_shares_no_other_artifacts(self):
        receipt = self.receive()
        offer = self.h.get(self.offer)
        proposal = self.h.get(self.h.get(receipt)["proposal"])
        tool = proposal["tools"]["helper.py"]
        refs = authoring.reference(self.a, receipt, tools=["helper.py"])
        self.assertEqual(set(refs), {"library/index.json", "library/" + tool})
        self.assertEqual(parse(refs["library/index.json"])["knowledge"], {})
        room = self.base / "next"
        inputs = self.args["inputs"] | refs
        key = authoring.export(self.h, room, **(self.args | {"inputs": inputs}))
        self.assertNotEqual(self.h.get(key)["inputs"], offer["inputs"])
        self.assertFalse(any((room / "tools").iterdir()))
        self.assertEqual((room / "library" / tool).read_bytes(), self.a.read(tool))
        with self.assertRaisesRegex(Refusal, "missing_attachment"):
            authoring.reference(self.a, receipt, tools=["note"])
        with self.assertRaisesRegex(Refusal, "separate_roots"):
            authoring.export(self.h, self.a.root / "room", **self.args)

    def test_no_authority_from_workspace(self):
        for message in [
            b"not a record",
            b'{"blobs":[],"proposal":{},"blobs":[]}',
            canonical(parse(self.msg) | {"approve": True}),
            canonical(parse(self.msg) | {"blobs": [None]}),
            canonical(parse(self.msg) | {"blobs": ["?"]}),
        ]:
            with self.assertRaisesRegex(Refusal, "invalid_authoring"):
                self.receive(message=message)
        with self.assertRaisesRegex(Refusal, "delivery_size"):
            self.receive(max_bytes=1)
        with self.assertRaisesRegex(Refusal, "closed_offer"):
            self.receive(active_offer=None)
        obj = parse(self.msg)
        obj["blobs"][0] = base64.b64encode(b"changed").decode()
        with self.assertRaisesRegex(Refusal, "artifact_mismatch"):
            self.receive(message=canonical(obj))
        # An editor may overwrite all the local instructions and the offer.
        job = self.h.get(self.offer) | {"part": "model"}
        (self.room / "offer.json").write_bytes(canonical(job))
        with self.assertRaisesRegex(Refusal, "wrong_offer"):
            self.receive(message=deliver.pack(self.room))
        self.assertEqual(self.h.history(), [self.h.get(self.parent)])

    def test_failed_practice_allows_a_changed_batch_with_fresh_runs(self):
        lab = self.base / "retry"
        lab.mkdir()
        h = History(
            self.a,
            BIN / "weftlark-learn",
            subject="retry",
            world="simulation",
            domain=b"another-fixture",
        )
        base = self.a.publish(bench.config(), bench.behavior(canonical(policy.BASELINE)))
        parent = h.append(h.packet("seed", base, previous=None, actor="lab", reason=b"test"))
        room = self.base / "retry-author"
        active = authoring.export(
            h, room, **(self.args | {"parent": parent, "format": policy.FORMAT})
        )
        job = dict(
            offer=active,
            base=base,
            parent=parent,
            scans=[],
            sdk="retry",
            plan=h.store(dict(practice=plan.PRACTICE, holdout=plan.PAIRS)),
        )

        def offer(gain):
            motion = [[gain, gain]] * 16 + [[1000, 1000]] * 4
            (room / "skills/candidate").write_bytes(canonical({"tables": [motion]}))
            return study.practice(
                h, lab, job, BIN / "weftlark-author", "writer", deliver.pack(room)
            )

        def simulate(archive, sdk, scene, name, release):
            table = h.get(h.get(release)["artifacts"]["memory"])
            return dict(
                run=name,
                scene=scene,
                evidence=archive.put(name.encode()),
                commands=20,
                receipts=20,
                asks=[],
                result="success" if table[0][0] else "failure",
                grade=dict(error_um=10, speed_um_s=50),
            )

        with patch.object(bench, "run_trial", side_effect=simulate):
            with self.assertRaisesRegex(Refusal, "no_eligible_table"):
                offer(0)
            with self.assertRaisesRegex(Refusal, "already_evaluated"):
                offer(0)
            with self.assertRaisesRegex(Refusal, "unchanged"):
                offer(1000)
            change = h.get(offer(500)["change"])
            with self.assertRaisesRegex(Refusal, "already_submitted"):
                offer(450)
        self.assertEqual(len(h.get(change["method"])["declined"]), 2)
        self.assertEqual(len({p["run"] for p in change["practice"]}), 9)
        self.assertEqual(h.history(), [h.get(parent)])

    def test_preserve_originals(self):
        with self.assertRaises(FileExistsError):
            authoring.export(self.h, self.room, **self.args)
        (self.room / "TASK.md").write_bytes(b"edited")
        self.assertEqual(self.a.read(self.h.get(self.offer)["brief"]), b"settle")
        for name in ("../test", "perception/../notes", "tools/a", "/x"):
            with self.assertRaisesRegex(Refusal, "invalid_input"):
                authoring.export(
                    self.h, self.base / "bad", **(self.args | {"inputs": {name: b""}})
                )
        with self.assertRaisesRegex(Refusal, "stale_selection"):
            authoring.export(self.h, self.base / "old", **(self.args | {"parent": "0" * 64}))
        with self.assertRaisesRegex(ValueError, "invalid name"):
            deliver.pack(self.room, tools=["../TASK.md"])
        (self.room / "tools/alias").symlink_to(self.room / "TASK.md")
        with self.assertRaisesRegex(ValueError, "regular file"):
            deliver.pack(self.room, tools=["alias"])

    def test_missing_archived_input_blocks_receipt(self):
        ref = self.h.get(self.h.get(self.offer)["inputs"])["perception/trial/1.bin"]
        (self.a.root / ref).unlink()
        with self.assertRaises(FileNotFoundError):
            self.receive()


if __name__ == "__main__":
    BIN = Path(sys.argv.pop(1)).resolve()
    unittest.main()
