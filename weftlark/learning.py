"""Offline Learning 1 history. Candidate branches never mutate a running endpoint."""

import json
import os
import subprocess
from pathlib import Path

from .lock import Archive, Refusal, canonical, digest, parse, require


def identity(record):
    return digest(canonical(record))


def _invoke(checker, packet, *args):
    result = subprocess.run(
        [checker, *args],
        input=canonical(packet) + b"\n",
        capture_output=True,
        check=True,
        timeout=10,
    )
    return parse(result.stdout)


def _accepted(reply, packet, selection=None):
    if reply["error"] is not None:
        raise Refusal(reply["error"])
    if selection is None:
        selection = packet["selection"]
    require(reply["accepted"] == identity(selection), "selection_mismatch")
    return reply["accepted"]


def decide(checker, packet, *, selection=None):
    """Use the independent Rust checker before publishing a default for future runs."""
    return _accepted(_invoke(checker, packet), packet, selection)


class History:
    """One subject, world and applicability domain in a trusted local archive.

    Each immutable choice has at most one successor. Hard-link creation is the
    compare-and-append point. Published choices, branches and raw measurements
    are separate. Applications bind identities, conditions and evidence sources.
    """

    def __init__(self, archive: Archive, checker: Path, *, subject, world, domain: bytes):
        self.archive = archive
        self.checker = checker
        self.scope = {"subject": subject, "world": world, "domain": archive.put(domain)}
        self.links = archive.root / "choices" / identity(self.scope)
        self.links.mkdir(parents=True, exist_ok=True)
        self._profile = {"learning": "1"}

    def _check_profile(self, *, create=False):
        """Keep a protected history from being reopened with a weaker application API."""
        link = self.links / "profile"
        if not link.exists():
            if (self.links / "seed").exists():
                # Original Learning 1 histories did not carry a profile marker.
                require(self._profile == {"learning": "1"}, "wrong_profile")
                return
            if not create:
                return
            try:
                os.link(self.archive.root / self.store(self._profile), link)
            except FileExistsError:
                pass
        require(link.read_bytes() == canonical(self._profile), "wrong_profile")

    def get(self, key):
        return parse(self.archive.read(key))

    def store(self, record):
        return self.archive.put(canonical(record))

    def _check_release(self, release_id):
        release = self.get(release_id)
        for ref in release["artifacts"].values():
            if ref is not None:
                self.archive.read(ref)

    def history(self):
        """Load snapshots in selection order. Never accept a broken or replaced link."""
        result = []
        previous = None
        while True:
            link = self.links / (previous or "seed")
            try:
                record = parse(link.read_bytes())
            except FileNotFoundError:
                return result
            key = identity(record)
            require(
                self.get(key) == record and record["previous"] == previous, "broken_history"
            )
            require(all(record[k] == v for k, v in self.scope.items()), "wrong_domain")
            result.append(record)
            previous = key

    def resolve(self, expected_selection, *, evidence, assess):
        """Return a release for staging only after checking today's domain evidence.

        The assessment is application-specific. An asynchronous verifier cannot
        revive a choice retired while it was inspecting the evidence. A later
        change to the default never edits a staged or running binding.
        """

        def current():
            self._check_profile()
            choices = self.history()
            require(choices and identity(choices[-1]) == expected_selection, "stale_selection")
            return choices[-1]["release_id"]

        release_id = current()
        require(isinstance(evidence, bytes) and evidence, "domain_unknown")
        result = assess(self.archive.read(self.scope["domain"]), evidence)
        require(result in ("pass", "fail", "unknown"), "invalid_assessment")
        require(result != "unknown", "domain_unknown")
        require(result == "pass", "outside_domain")
        self._check_release(release_id)
        require(current() == release_id, "stale_selection")
        return release_id

    def propose(self, parent, candidate, *, part, author, method, practice, plan, holdout):
        return self.store(
            dict(
                learning="1",
                kind="change",
                parent=parent,
                candidate=candidate,
                part=part,
                author=author,
                method=self.archive.put(method),
                practice=practice,
                plan=self.archive.put(plan),
                holdout=holdout,
            )
        )

    def review(self, change, *, reviewer, report, trials):
        """Preserve unfavorable reviews too. Selection is a separate operation."""
        return self.store(
            dict(
                learning="1",
                kind="review",
                change=change,
                reviewer=reviewer,
                report=self.archive.put(report),
                trials=trials,
            )
        )

    def packet(self, action, release_id, *, previous, actor, reason, review=None):
        """Prepare an offline comparison. Callers supply the head they actually reviewed."""
        selection = dict(
            learning="1",
            kind="selection",
            action=action,
            release_id=release_id,
            previous=previous,
            actor=actor,
            reason=self.archive.put(reason),
            review=review,
            **self.scope,
        )
        packet = dict(
            history=self.history(),
            selection=selection,
            base=None,
            candidate=None,
            change=None,
            review=None,
        )
        if review is not None:
            r = self.get(review)
            c = self.get(r["change"])
            base = self.get(c["parent"])["release_id"]
            packet.update(
                change=c, review=r, base=self.get(base), candidate=self.get(release_id)
            )
        return packet

    def _before_publish(self, selection):
        """Last application check before a conditional append. Never grants dispatch."""

    def _check_selection(self, packet):
        return decide(self.checker, packet)

    def _check_snapshot(self, packet):
        self._check_profile()
        s = packet["selection"]
        require(all(s[k] == v for k, v in self.scope.items()), "wrong_domain")
        require(canonical(packet["history"]) == canonical(self.history()), "stale_selection")

    def append(self, packet):
        """Select once. A caller cannot replace an existing choice, even after a rollback."""
        self._check_snapshot(packet)
        s = packet["selection"]
        accepted = self._check_selection(packet)
        # Re-read artifacts after review. A missing archive object blocks rollback too.
        self._check_release(s["release_id"])
        self.archive.read(s["domain"])
        self.archive.read(s["reason"])
        if s["review"] is not None:
            r = self.get(s["review"])
            c = self.get(r["change"])
            for ref in [c["method"], c["plan"], r["report"]]:
                self.archive.read(ref)
            for item in c["practice"]:
                self.archive.read(item["evidence"])
            for trial in r["trials"]:
                for side in ("before", "after"):
                    self.archive.read(trial[side]["evidence"])
        require(accepted == self.store(s), "selection_mismatch")
        self._before_publish(s)
        self._check_profile(create=True)
        try:
            os.link(self.archive.root / accepted, self.links / (s["previous"] or "seed"))
        except FileExistsError:
            raise Refusal("stale_selection") from None
        return accepted


class ComparedHistory(History):
    """Require Comparison 1 on every promotion in a new learning history.

    plan_for(parent) returns the plan digest pinned independently for this scope.
    The host authenticates the reviewer, opens the original sources and serializes
    changes of policy with publication. A pin is not an approval to actuate.
    """

    def __init__(self, archive, checker, *, plan_for, **scope):
        super().__init__(archive, checker, **scope)
        self._profile.update(comparison="1")
        self.plan_for = plan_for

    def _pin(self, parent, expected):
        pin = self.plan_for(parent)
        require(isinstance(pin, str) and pin == expected, "wrong_plan")
        return pin

    def _comparison(self, packet):
        require(packet["selection"]["action"] == "promote", "invalid_comparison")
        change, review = packet.get("change"), packet.get("review")
        require(
            isinstance(change, dict)
            and isinstance(change.get("plan"), str)
            and isinstance(review, dict)
            and isinstance(review.get("report"), str),
            "invalid_learning",
        )
        pin = self._pin(packet["selection"]["previous"], change["plan"])
        plan = self.get(pin)
        report = self.get(review["report"])
        reply = _invoke(
            self.checker,
            dict(learning=packet, plan=plan, report=report),
            "--comparison",
            pin,
        )
        if reply["groups"] is not None:
            self.archive.read(plan["criteria"])
            for pair in report["groups"].values():
                for side in pair.values():
                    self.archive.read(side["evidence"])
        return reply

    def feedback(self, packet):
        """Return per-condition diagnostics without publishing a selection."""
        self._check_snapshot(packet)
        reply = self._comparison(packet)
        return {"error": reply["error"], "groups": reply["groups"]}

    def _check_selection(self, packet):
        if packet["selection"]["action"] != "promote":
            return super()._check_selection(packet)
        return _accepted(self._comparison(packet), packet)

    def _before_publish(self, selection):
        if selection["action"] != "promote":
            return
        review = self.get(selection["review"])
        change = self.get(review["change"])
        # The submitted base snapshot cannot establish that rollback is still possible.
        self._check_release(self.get(change["parent"])["release_id"])
        self._pin(selection["previous"], change["plan"])


def _git_writer(destination, branch):
    """Create a new bare Git view of small records only. Never update a user's repository."""
    root = Path(destination)
    root.mkdir(parents=True, exist_ok=False)
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}

    def git(*args, data=b""):
        proc = subprocess.run(
            [
                "git",
                "-c",
                "user.name=Weftlark archive",
                "-c",
                "user.email=archive@localhost",
                *args,
            ],
            cwd=root,
            env=env,
            input=data,
            capture_output=True,
            check=True,
            timeout=15,
        )
        return proc.stdout.decode().strip()

    def commit(files, parents, message, *, text_files=None):
        entries = []
        blobs = {
            name + ".json": (json.dumps(record, sort_keys=True, indent=2) + "\n").encode()
            for name, record in files.items()
        }
        for name, data in (text_files or {}).items():
            require(name.isascii() and all(c.isalnum() or c in "_.-" for c in name), "bad_name")
            require(b"\0" not in data, "not_text")
            try:
                data.decode("utf-8")
            except UnicodeDecodeError:
                raise Refusal("not_text") from None
            blobs["code-" + name + ".txt"] = data
        for name, data in sorted(blobs.items()):
            blob = git("hash-object", "-w", "--stdin", data=data)
            entries.append(f"100644 blob {blob}\t{name}\n")
        tree = git("mktree", data="".join(entries).encode())
        args = [item for parent in parents for item in ("-p", parent)]
        return git("commit-tree", tree, *args, "-m", message)

    git("init", "--bare", "--initial-branch=" + branch, ".")
    return git, commit


def export_git(history, reviews, destination):
    """Export one choice history, including the supplied unsuccessful reviews."""
    git, commit = _git_writer(destination, "selected")
    choices = history.history()
    branches = {key: history.get(key) for key in reviews}
    heads = {}
    previous = ""
    for selection in choices:
        key = identity(selection)
        parents = [previous] if previous else []
        if selection["review"]:
            parents.append(heads[selection["review"]])
        files = {"selection": selection, "release": history.get(selection["release_id"])}
        current = commit(files, parents, selection["action"] + " " + key)
        git("update-ref", "refs/heads/selected", current, previous)
        previous = current
        for ref, review in branches.items():
            change = history.get(review["change"])
            if change["parent"] != key:
                continue
            branch = commit(
                {
                    "release": history.get(change["candidate"]),
                    "change": change,
                    "review": review,
                },
                [current],
                "review " + ref,
            )
            git("update-ref", "refs/heads/reviews/" + ref, branch, "")
            heads[ref] = branch
    require(set(heads) == set(branches), "unknown_choice")
    git("fsck", "--full")
