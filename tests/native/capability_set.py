"""Offline capability revisions, original files and opt-in Git projections."""

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from weftlark.capability import resolve
from weftlark.capability_set import CapabilityHistory, export_git, policy_id
from weftlark.learning import identity
from weftlark.lock import Archive, Refusal, canonical, digest, parse

ROOT = Path(__file__).resolve().parents[2]
SCOPE = dict(subject="sorter", world="simulation", domain=b"integer records")
OLD = b"def row_key(row):\n    return row[0]\n"
NEW = b"def row_key(row):\n    return int(row[0])\n"
PRIVATE = b"def private_label(row):\n    return row[-1]\n"
LARGE = b"raw acceptance examples\n" * 16384


def entry(archive, name, code, *, kind="behavior", selection=None):
    port = dict(
        interface=name,
        revision="1",
        mode="invoke",
        frame="batch",
        unit="row",
        result="exact",
        on_loss="block",
        schema=digest(name.encode()),
    )
    return dict(
        need=dict(port=port, kinds=[kind], period_ns="10", within_ns="12", limits={}),
        criterion=archive.put(LARGE if kind == "memory" else (kind + "." + name).encode()),
        kind=kind,
        implementation=digest(b"installed-" + (code or name.encode())),
        code=archive.put(code) if code is not None else None,
        selection=selection,
    )


class Revisions(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.archive = Archive(self.root / "objects")
        self.pins = {}
        self.h = self.reopen()
        seed = parse((ROOT / "protocol/profiles/learning/learning-v1-cases.json").read_bytes())["sample"]["seed"]
        memory = entry(
            self.archive, "cache", None, kind="memory", selection=seed | self.h.scope
        )
        entries = dict(
            order=entry(self.archive, "order", OLD),
            label=entry(self.archive, "label", PRIVATE),
            cache=memory,
        )
        self.first = dict(
            capability_set="1",
            scope=self.h.scope,
            previous=None,
            source=None,
            entries=entries,
            withdrawn={},
        )
        self.authorize(self.first)
        self.key = self.h.append(self.first)
        self.assertEqual(self.key, identity(self.first))
        self.new = entry(self.archive, "order", NEW)
        self.second = self.first | dict(
            previous=self.key, entries=entries | {"order": self.new}
        )
        self.authorize(self.second)

    def reopen(self, policy_for=None):
        return CapabilityHistory(
            Archive(self.archive.root), CHECKER, policy_for=policy_for or self.pins.get, **SCOPE
        )

    def authorize(self, revision):
        needs = {
            name: dict(need=item["need"], criterion=item["criterion"])
            for name, item in revision["entries"].items()
        }
        pin = identity(revision | {"entries": needs})
        self.assertEqual(policy_id(revision), pin)
        self.pins[revision["previous"]] = pin

    def test_foreign_revision_is_only_a_reference(self):
        peer = Archive(self.root / "peer")
        scope = dict(subject="peer", world="simulation", domain=peer.put(b"text records"))
        service = entry(peer, "order", b"peer service", kind="service")
        choice = self.first["entries"]["cache"]["selection"] | scope
        memory = entry(peer, "cache", None, kind="memory", selection=choice)
        foreign = self.first | dict(scope=scope, entries={"order": service, "cache": memory})
        source = peer.put(canonical(foreign))
        local = self.second | {"source": source}
        self.authorize(local)
        with self.assertRaises(FileNotFoundError):
            self.h.append(local)
        self.archive.put(peer.read(source))
        with self.assertRaisesRegex(Refusal, "wrong_selection"):
            self.h.append(local | {"entries": local["entries"] | {"cache": memory}})
        self.assertEqual(self.reopen().append(local), identity(local))
        self.assertEqual(self.reopen().history(), [self.first, local])
        self.assertFalse((self.archive.root / service["code"]).exists())

    def test_local_history_cannot_be_its_own_source(self):
        local = self.second | {"source": self.key}
        self.authorize(local)
        with self.assertRaisesRegex(Refusal, "wrong_source"):
            self.h.append(local)
        self.assertEqual(self.reopen().history(), [self.first])

    def test_match_needs_the_current_revision_and_implementation(self):
        sample = parse((ROOT / "protocol/profiles/runtime/capability-v1-cases.json").read_bytes())["sample"]
        scope = sample["scope"] | {"host": self.h.scope["subject"]}
        pin = identity(scope)

        def snapshot(item):
            offer = sample["offers"]["catch"] | dict(
                entry="local.order",
                port=item["need"]["port"],
                implementation=item["implementation"],
                requires={},
            )
            proof = sample["checks"]["catch"] | dict(
                scope=pin, offer=identity(dict(id="key", offer=offer))
            )
            return sample | dict(
                scope=scope, goal=item["need"], offers={"key": offer}, checks={"key": proof}
            )

        old = snapshot(self.first["entries"]["order"])
        self.assertEqual(self.h.resolve(self.key, "order", old, scope_id=pin), resolve(old))
        current = self.reopen().append(self.second)
        new = snapshot(self.new)
        for revision, name, data, reason in (
            (self.key, "order", old, "stale_revision"),
            (current, "missing", new, "unlisted"),
            (current, "order", old, "wrong_implementation"),
        ):
            with self.assertRaisesRegex(Refusal, reason):
                self.h.resolve(revision, name, data, scope_id=pin)
        self.assertEqual(self.h.resolve(current, "order", new, scope_id=pin), resolve(new))

    def test_explicit_withdrawal_and_restore_as_a_new_revision(self):
        retained = self.second["entries"].copy()
        del retained["label"]
        silent = self.second | {"entries": retained}
        self.authorize(silent)
        with self.assertRaisesRegex(Refusal, "wrong_withdrawal"):
            self.h.append(silent)
        reason = self.archive.put(b"retire optional labels")
        removed = silent | {"withdrawn": {"label": reason}}
        self.authorize(removed)
        second = self.h.append(removed)
        with self.assertRaisesRegex(Refusal, "stale_revision"):
            self.reopen().append(self.first)
        restored = self.first | {"previous": second}
        self.authorize(restored)
        third = self.reopen().append(restored)
        self.assertEqual(third, identity(restored))
        self.assertNotEqual(third, self.key)
        self.assertEqual(self.reopen().history(), [self.first, removed, restored])

    def test_originals_required_before_publication(self):
        reason = self.archive.put(b"pause labeling")
        revision = self.second | dict(
            entries=dict(order=self.new, cache=self.first["entries"]["cache"]),
            withdrawn={"label": reason},
        )
        self.authorize(revision)
        for ref in (self.new["code"], self.new["criterion"], digest(LARGE), reason):
            with self.subTest(original=ref):
                raw = self.archive.read(ref)
                (self.archive.root / ref).unlink()
                try:
                    with self.assertRaises(FileNotFoundError):
                        self.reopen().append(revision)
                    self.assertEqual(self.h.history(), [self.first])
                finally:
                    self.archive.put(raw)
        self.assertEqual(self.reopen().append(revision), identity(revision))

    def test_changed_or_revoked_policy(self):
        weaker = self.new | {"criterion": self.archive.put(b"unchecked order")}
        changed = self.second | {"entries": self.second["entries"] | {"order": weaker}}
        with self.assertRaisesRegex(Refusal, "wrong_policy"):
            self.h.append(changed)

        def revoke(previous):
            self.assertEqual(previous, self.key)
            return self.pins.pop(previous, None)

        with self.assertRaisesRegex(Refusal, "wrong_policy"):
            self.reopen(revoke).append(self.second)
        self.assertEqual(self.h.history(), [self.first])

    def test_one_successor_even_with_competing_writers(self):
        other = entry(self.archive, "order", b"alternate implementation")
        competing = self.second | {"entries": self.second["entries"] | {"order": other}}
        self.assertEqual(policy_id(competing), self.pins[self.key])
        published = []

        def interleave(previous):
            if not published:
                published.append(self.h.append(competing))
            return self.pins.get(previous)

        with self.assertRaisesRegex(Refusal, "stale_revision"):
            self.reopen(interleave).append(self.second)
        self.assertEqual(published, [identity(competing)])
        self.assertEqual(self.reopen().history(), [self.first, competing])

    @unittest.skipUnless(shutil.which("git"), "optional Git mirror")
    def test_failed_text_export_can_retry_without_overwriting(self):
        invalid = {
            "order": entry(self.archive, "order", b"code\0data"),
            "label": entry(self.archive, "label", b"code\xffdata"),
        }
        revision = self.second | {"entries": self.second["entries"] | invalid}
        self.h.append(revision)

        def contents(root):
            return {
                p.relative_to(root): digest(p.read_bytes())
                for p in root.rglob("*")
                if p.is_file()
            }

        original = contents(self.archive.root)
        for name, item in invalid.items():
            with self.subTest(code=name):
                repo = self.root / (name + ".git")
                with self.assertRaisesRegex(Refusal, "^not_text$"):
                    export_git(self.h, repo, include_code=(digest(OLD), item["code"]))
                self.assertFalse(repo.exists())
                self.assertEqual(contents(self.archive.root), original)

                export_git(self.h, repo)
                git = ["git", "-C", repo]
                count = subprocess.check_output(
                    [*git, "rev-list", "--count", "HEAD"], timeout=10
                )
                self.assertEqual(count, b"2\n")
                names = subprocess.check_output(
                    [*git, "ls-tree", "--name-only", "HEAD"], timeout=10
                )
                self.assertEqual(names.splitlines(), [b"changes.json", b"revision.json"])
                saved = contents(repo)
                with self.assertRaises(FileExistsError):
                    export_git(self.h, repo, include_code=(digest(OLD),))
                self.assertEqual(contents(repo), saved)
                self.assertEqual(contents(self.archive.root), original)

    @unittest.skipUnless(shutil.which("git"), "optional Git mirror")
    def test_git_only_exports_explicitly_selected_code(self):
        self.h.append(self.second)
        branch = "capabilities/" + identity(self.h.scope)
        for name, allowed in (
            ("metadata", ()),
            ("latest", (digest(NEW),)),
            ("readable", (digest(OLD), digest(NEW))),
        ):
            repo = self.root / (name + ".git")
            options = {"include_code": allowed} if allowed else {}
            export_git(self.reopen(), repo, **options)

            def git(*args, repo=repo):
                return subprocess.check_output(["git", "-C", repo, *args], timeout=10)

            self.assertEqual(git("rev-parse", "--is-bare-repository"), b"true\n")
            self.assertEqual(
                git("for-each-ref", "--format=%(refname:short)").decode().strip(), branch
            )
            commits = git("rev-list", "--reverse", branch).decode().splitlines()
            self.assertEqual(len(commits), 2)
            objects = git("cat-file", "--batch-all-objects", "--batch")
            self.assertLess(len(objects), len(LARGE))
            self.assertNotIn(b"private_label", objects)
            self.assertNotIn(b"raw acceptance examples", objects)
            for commit, revision, raw in zip(
                commits, [self.first, self.second], [OLD, NEW], strict=True
            ):
                expected = {"revision.json", "changes.json"}
                if digest(raw) in allowed:
                    expected.add("code-order.txt")
                    self.assertEqual(git("show", commit + ":code-order.txt"), raw)
                else:
                    self.assertNotIn(raw, objects)
                self.assertEqual(
                    set(git("ls-tree", "--name-only", commit).decode().splitlines()), expected
                )
                self.assertEqual(parse(git("show", commit + ":revision.json")), revision)
                review = parse(git("show", commit + ":changes.json"))
                self.assertEqual(review["revision_id"], identity(revision))
                self.assertEqual(
                    review["changes"]["order"], "added" if raw == OLD else "updated"
                )
            if len(allowed) == 2:
                diff = git("diff", *commits, "--", "code-order.txt")
                self.assertIn(b"-    return row[0]", diff)
                self.assertIn(b"+    return int(row[0])", diff)
            elif not allowed:
                self.assertNotIn(b"def row_key", objects)


if __name__ == "__main__":
    CHECKER = Path(sys.argv.pop(1)).resolve(strict=True)
    unittest.main()
