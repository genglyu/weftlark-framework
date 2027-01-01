"""Offline Capability Set 1 history. Declarations never install code or confer authority."""

import os
import tempfile
from pathlib import Path

from .learning import _git_writer, _invoke, identity
from .lock import DIGEST, Refusal, canonical, parse, require


def _policy(revision):
    targets = {
        name: {"need": item["need"], "criterion": item["criterion"]}
        for name, item in revision["entries"].items()
    }
    return revision | {"entries": targets}


def policy_id(revision):
    """Compute the policy ID from a trusted specification, independent of the build."""
    return identity(_policy(revision))


class CapabilityHistory:
    """One local line of capability declarations, with optional donor references.

    policy_for(previous) supplies the target policy ID for this scope. Protect the
    archive and serialize policy changes with publication. The host separately
    authorizes actual use of a revision and verifies current evidence.
    """

    def __init__(self, archive, checker, *, subject, world, domain: bytes, policy_for):
        self.archive = archive
        self.checker = checker
        self.policy_for = policy_for
        self.scope = {"subject": subject, "world": world, "domain": archive.put(domain)}
        self.links = archive.root / "capabilities" / identity(self.scope)
        self.links.mkdir(parents=True, exist_ok=True)

    def _get(self, key):
        if key is None:
            return None
        record = parse(self.archive.read(key))
        require(identity(record) == key, "broken_history")
        return record

    def history(self):
        """Return the receiver's ordered revisions, without importing donor history."""
        result = []
        previous = None
        while True:
            link = self.links / (previous or "seed")
            try:
                data = link.read_bytes()
            except FileNotFoundError:
                return result
            record = parse(data)
            key = identity(record)
            require(
                record["scope"] == self.scope
                and record["previous"] == previous
                and self.archive.read(key) == data,
                "broken_history",
            )
            result.append(record)
            previous = key

    def _head(self):
        records = self.history()
        return identity(records[-1]) if records else None

    def _review(self, revision, pin):
        require(isinstance(pin, str) and DIGEST.fullmatch(pin), "wrong_policy")
        packet = dict(
            revision=revision,
            previous=self._get(revision.get("previous")),
            source=self._get(revision.get("source")),
        )
        result = _invoke(self.checker, packet, "--revision", pin)
        if result["error"] is not None:
            raise Refusal(result["error"])
        require(result["revision_id"] == identity(revision), "wrong_revision")
        return result

    def append(self, revision):
        """Record a declaration, including explicit retirements. Never move a prior link."""
        revision = parse(canonical(revision))
        require(isinstance(revision, dict), "invalid_revision")
        require(revision.get("scope") == self.scope, "wrong_scope")
        previous = self._head()
        require(revision.get("previous") == previous, "stale_revision")
        pin = self.policy_for(previous)
        self._review(revision, pin)
        self.archive.read(self.scope["domain"])
        for item in revision["entries"].values():
            self.archive.read(item["criterion"])
            if item["code"] is not None:
                self.archive.read(item["code"])
        for reason in revision["withdrawn"].values():
            self.archive.read(reason)
        # Keep the exact target projection with the revision for offline audit.
        require(self.archive.put(canonical(_policy(revision))) == pin, "wrong_policy")
        key = self.archive.put(canonical(revision))
        require(self.policy_for(previous) == pin, "wrong_policy")
        try:
            os.link(self.archive.root / key, self.links / (previous or "seed"))
        except FileExistsError:
            raise Refusal("stale_revision") from None
        return key

    def resolve(self, revision_id, name, snapshot, *, scope_id):
        """Check this history's current declaration against a freshly supplied scope."""
        require(revision_id is not None and self._head() == revision_id, "stale_revision")
        require(isinstance(scope_id, str) and DIGEST.fullmatch(scope_id), "wrong_scope")
        revision = self._get(revision_id)
        reply = _invoke(
            self.checker,
            dict(revision=revision, name=name, snapshot=snapshot),
            "--match",
            revision_id,
            scope_id,
        )
        if reply["error"] is not None:
            raise Refusal(reply["error"])
        require(reply["plan_id"] == identity(reply["plan"]), "wrong_plan")
        self.archive.read(revision["entries"][name]["criterion"])
        require(self._head() == revision_id, "stale_revision")
        return reply


def export_git(history, destination, *, include_code=()):
    """Build a new, bare first-parent view. Only explicitly allowed source bytes enter Git."""
    root = Path(destination)
    if os.path.lexists(root):
        raise FileExistsError(root)
    root.parent.mkdir(parents=True, exist_ok=True)
    # Use a private sibling until all source bytes and the entire Git view pass.
    with tempfile.TemporaryDirectory(dir=root.parent) as tmp:
        staging = Path(tmp) / "view.git"
        _write_view(history, staging, frozenset(include_code))
        if os.path.lexists(root):
            raise FileExistsError(root)
        staging.rename(root)


def _write_view(history, destination, allow):
    branch = "capabilities/" + identity(history.scope)
    git, commit = _git_writer(destination, branch)
    previous = ""
    for revision in history.history():
        # Reconstruct the diff from the historical policy, never today's approval.
        policy = policy_id(revision)
        history.archive.read(policy)
        review = history._review(revision, policy)
        sources = {
            name: history.archive.read(item["code"])
            for name, item in revision["entries"].items()
            if item["code"] is not None and item["code"] in allow
        }
        previous = commit(
            {"revision": revision, "changes": review},
            [previous] if previous else [],
            "capabilities " + review["revision_id"],
            text_files=sources,
        )
    if previous:
        git("update-ref", "refs/heads/" + branch, previous, "")
    git("fsck", "--full")
