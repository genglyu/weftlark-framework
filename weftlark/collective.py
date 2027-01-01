"""Offline Collective 1. A recipient owns its history, context and private fit.

No network discovery, device access or implicit source trust. Use a trusted
snapshot provider and obtain origin and ancestor pins independently. The public
API here is for a single local writer of a given subject/world/domain history.
"""

from dataclasses import dataclass
from pathlib import Path

from .learning import History, decide, identity
from .lock import DIGEST, TOKEN, Archive, Refusal, canonical, digest, parse, require


def _digest(s):
    return isinstance(s, str) and DIGEST.fullmatch(s) is not None


def _token(s):
    return isinstance(s, str) and TOKEN.fullmatch(s) is not None


def _table(slots):
    require(
        isinstance(slots, dict) and all(_token(k) and _digest(v) for k, v in slots.items()),
        "invalid_collective",
    )


def _shared_entries(record):
    """Apply the same direct-reference disclosure check as the Rust catalog."""
    require(isinstance(record, dict), "wrong_origin")
    unit, ctx = record.get("unit"), record.get("context")
    require(isinstance(unit, dict) and isinstance(ctx, dict), "wrong_origin")
    table = unit.get("portable")
    _table(table)
    private = (unit.get("local"), ctx.get("adapter"), ctx.get("calibration"))
    require(all(map(_digest, private)), "wrong_origin")
    require(set(private).isdisjoint(table.values()), "private_reference")
    return table


class Conflict(Refusal):
    """Keys still requiring a choice, with each changed branch and its proposed value."""

    def __init__(self, choices):
        super().__init__("unresolved_conflict")
        self.choices = choices


def merge(ancestor, branches, *, resolve=None):
    """Three-way or multi-way merge of atomic portable entries.

    Keys of branches are immutable *selection* IDs, including the local head.
    Values of resolve are IDs of changed branches, never raw parameter values.
    A missing slot denotes deletion. No private coefficients are considered.
    """
    resolve = {} if resolve is None else resolve
    _table(ancestor)
    _table(resolve)
    require(len(branches) >= 2, "wrong_method")
    keys = set(ancestor)
    for key, table in branches.items():
        require(_digest(key), "wrong_origin")
        _table(table)
        keys.update(table)
    result, unresolved, conflicts = {}, {}, set()
    for name in sorted(keys):
        old = ancestor.get(name)
        edits = {k: m.get(name) for k, m in branches.items() if m.get(name) != old}
        if len(set(edits.values())) > 1:
            conflicts.add(name)
            pick = resolve.get(name)
            if pick not in edits:
                unresolved[name] = edits
                continue
            chosen = edits[pick]
        else:
            chosen = next(iter(edits.values()), old)
        if chosen is not None:
            result[name] = chosen
    if unresolved:
        raise Conflict(unresolved)
    require(resolve.keys() == conflicts, "wrong_merge")
    return result


def package(archive: Archive, context, portable, local: bytes):
    """Build the one Lock 1 artifact that Learning 1 will compare."""
    _table(portable)
    for key in portable.values():
        archive.read(key)
    ctx = archive.put(canonical(context))
    return canonical(
        dict(collective="1", context=ctx, portable=portable, local=archive.put(local))
    )


def receipt(archive: Archive, *, context, group, run, release_id, trace: bytes, joint=None):
    """Preserve one trace and optionally separate evidence of the joint outcome."""
    record = dict(
        run=run,
        group=group,
        context=identity(context),
        release_id=release_id,
        trace=archive.put(trace),
        joint=archive.put(joint) if joint is not None else None,
    )
    return dict(run=run, evidence=archive.put(canonical(record)))


@dataclass(frozen=True)
class Contribution:
    """Exported metadata plus shareable bytes. Contains no private fit or run state."""

    origin: bytes
    entries: dict[str, bytes]

    def stage(self, archive: Archive, *, expected, relation, mapping: bytes):
        """Check a separately approved origin ID. Staging confers no selection."""
        require(isinstance(self.origin, bytes), "wrong_origin")
        record = parse(self.origin)
        require(
            canonical(record) == self.origin and identity(record) == expected, "wrong_origin"
        )
        table = _shared_entries(record)
        require(isinstance(self.entries, dict), "wrong_origin")
        entries = self.entries.copy()
        require(table.keys() == entries.keys(), "wrong_origin")
        require(
            relation in ("same", "mirror", "adapt") and isinstance(mapping, bytes),
            "wrong_method",
        )
        # Verify every slot before storing any incoming bytes. Two names may
        # refer to the same content, but each delivered copy must still match.
        objects = {}
        for slot, key in table.items():
            value = entries[slot]
            require(isinstance(value, bytes) and digest(value) == key, "artifact_mismatch")
            objects[key] = value
        for key, value in objects.items():
            require(archive.put(value) == key, "artifact_mismatch")
        mapping_id = archive.put(mapping)
        return dict(origin=archive.put(self.origin), relation=relation, mapping=mapping_id)


def method(archive, kind, algorithm: bytes, *, sources=(), ancestor=None, resolve=None):
    """Bytes for Learning 1 change.method. The recipient reviews the exact mapping."""
    return canonical(
        dict(
            collective="1",
            kind=kind,
            algorithm=archive.put(algorithm),
            sources=list(sources),
            ancestor=ancestor,
            resolve={} if resolve is None else resolve,
        )
    )


def _member_choice(s):
    # Seed and rollback use Learning 1 without a Collective promotion packet.
    # Validate the role selection shape on those paths and on every reload too.
    if not isinstance(s, dict) or set(s) != {
        "learning",
        "kind",
        "subject",
        "world",
        "domain",
        "action",
        "release_id",
        "previous",
        "review",
        "actor",
        "reason",
    }:
        return False
    if s["kind"] != "selection" or s["learning"] != "1":
        return False
    if not all(_token(s[k]) for k in ("actor", "subject")):
        return False
    if not all(_digest(s[k]) for k in ("release_id", "domain", "reason")):
        return False
    if s["action"] == "seed":
        return s["previous"] is None and s["review"] is None
    if s["action"] == "rollback":
        return _digest(s["previous"]) and s["review"] is None
    return s["action"] == "promote" and _digest(s["previous"]) and _digest(s["review"])


def _context_valid(ctx, scope):
    required = {"interface", "structure", "adapter", "calibration"}
    require(isinstance(ctx, dict), "wrong_context")
    require(ctx.keys() == scope.keys() | required | {"members"}, "wrong_context")
    require(all(ctx[k] == v for k, v in scope.items()), "wrong_context")
    require(all(_digest(ctx[k]) for k in required), "wrong_context")
    members = ctx["members"]
    require(isinstance(members, list), "wrong_context")
    actors = {ctx["subject"]}
    previous = ""
    for m in members:
        require(
            isinstance(m, dict) and set(m) == {"role", "selection", "context"}, "wrong_context"
        )
        require(
            _digest(m["context"]) and _token(m["role"]) and m["role"] > previous,
            "wrong_context",
        )
        s = m["selection"]
        require(
            _member_choice(s) and s["world"] == ctx["world"] and s["subject"] not in actors,
            "wrong_context",
        )
        actors.add(s["subject"])
        previous = m["role"]


class CollectiveHistory(History):
    """Learning history with a fixed recipient component and live context reader.

    snapshot() returns current, independently obtained context including role
    selections. All changes to this history must pass through this interface.
    As with History, protect the storage and the callers outside this library.
    """

    def __init__(self, archive, checker, collective_checker, *, part, snapshot, **scope):
        super().__init__(archive, checker, **scope)
        require(part in ("skill", "memory", "model", "planner", "arbiter"), "wrong_method")
        self.part = part
        self._profile.update(collective="1", part=part)
        self.collective_checker = Path(collective_checker)
        self.snapshot = snapshot

    def _current(self):
        ctx = parse(canonical(self.snapshot()))
        _context_valid(ctx, self.scope)
        for k in ("domain", "interface", "structure", "adapter", "calibration"):
            self.archive.read(ctx[k])
        return ctx

    def _unit(self, release, ctx):
        key = release["artifacts"][self.part]
        unit = self.get(key)
        require(
            set(unit) == {"collective", "context", "portable", "local"}
            and unit["collective"] == "1"
            and identity(unit) == key,
            "invalid_collective",
        )
        require(unit["context"] == identity(ctx), "wrong_context")
        require(self.get(unit["context"]) == ctx, "wrong_context")
        _table(unit["portable"])
        for item in [unit["local"], *unit["portable"].values()]:
            self.archive.read(item)
        return unit

    def selected(self):
        """Get the current choice, refusing stale calibration or member combinations."""
        self._check_profile()
        past = self.history()
        require(past, "unknown_choice")
        selection = past[-1]
        release = self.get(selection["release_id"])
        ctx = self._current()
        unit = self._unit(release, ctx)
        return dict(selection=selection, release=release, context=ctx, unit=unit)

    def resolve(self, expected_selection, *, evidence, assess):
        """Recheck the subject, members and any required approval after assessment."""
        key = super().resolve(expected_selection, evidence=evidence, assess=assess)
        require(identity(self.selected()["selection"]) == expected_selection, "stale_selection")
        return key

    def audit(self, selection):
        """Additional application records for an archived selection, if any."""
        return {}

    def member(self, role):
        active = self.selected()
        return dict(
            role=role, selection=active["selection"], context=identity(active["context"])
        )

    def share(self):
        active = self.selected()
        items = _shared_entries(active)
        objects = {key: self.archive.read(key) for key in dict.fromkeys(items.values())}
        return Contribution(
            canonical(active), {slot: objects[key] for slot, key in items.items()}
        )

    def _expand(self, packet, ctx, origins, ancestor):
        change = packet["change"]
        require(change["part"] == self.part, "wrong_method")
        how = self.get(change["method"])
        self.archive.read(how["algorithm"])
        proofs = []
        for item in how["sources"]:
            require(item["origin"] in origins, "wrong_origin")
            source = self.get(item["origin"])
            self.archive.read(item["mapping"])
            for value in _shared_entries(source).values():
                self.archive.read(value)
            proofs.append(source)
        if how["kind"] == "merge":
            require(
                isinstance(ancestor, str) and identity(how["ancestor"]) == ancestor,
                "wrong_ancestor",
            )
            for value in how["ancestor"]["portable"].values():
                self.archive.read(value)
        observations = list(change["practice"])
        for trial in packet["review"]["trials"]:
            observations.extend((trial["before"], trial["after"]))
        evidence = []
        for obs in observations:
            record = self.get(obs["evidence"])
            self.archive.read(record["trace"])
            if record["joint"] is not None:
                self.archive.read(record["joint"])
            evidence.append(record)
        return dict(
            collective="1",
            decision=packet,
            context=ctx,
            base_unit=self._unit(packet["base"], ctx),
            unit=self._unit(packet["candidate"], ctx),
            method=how,
            origins=proofs,
            evidence=evidence,
        )

    def validate(self, packet, *, origins=(), ancestor=None):
        """Pin trusted donor proofs and common ancestor separately from the proposal."""
        self._check_profile()
        # Normalize once. Never keep a caller's mutable nested packet during checks.
        packet = parse(canonical(packet))
        ctx = self._current()
        expected = identity(ctx)
        selection = packet["selection"]
        require(canonical(packet["history"]) == canonical(self.history()), "stale_selection")
        require(all(selection[k] == v for k, v in self.scope.items()), "wrong_domain")
        if selection["action"] == "promote":
            request = self._expand(packet, ctx, origins, ancestor)
            decide(self.collective_checker, request, selection=selection)
        else:
            decide(self.checker, packet)
            self._unit(self.get(selection["release_id"]), ctx)
        require(identity(self._current()) == expected, "wrong_context")
        return packet

    def _before_publish(self, selection):
        self._unit(self.get(selection["release_id"]), self._current())

    def append(self, packet, *, origins=(), ancestor=None):
        checked = self.validate(packet, origins=origins, ancestor=ancestor)
        return super().append(checked)

    def inspect(self, choice, pin, artifacts):
        """Before loading, compare the approved choice, current context and Lock 1."""
        active = self.selected()
        require(identity(active["selection"]) == choice, "stale_selection")
        record = self.archive.inspect(pin, artifacts)
        binding = record["binding"]
        ctx = active["context"]
        require(binding["world"] == ctx["world"], "wrong_world")
        require(binding["configure"]["resource"] == ctx["subject"], "wrong_context")
        require(binding["configure"]["context"] == identity(ctx), "wrong_context")
        require(binding["release_id"] == active["selection"]["release_id"], "wrong_release")
        for key in ("adapter", "calibration"):
            require(binding["artifacts"][key] == ctx[key], "wrong_context")
        require(identity(self.selected()["selection"]) == choice, "stale_selection")
        return record


def export_git(histories, destination):
    """Export selected/<scope> and reviews/<review> in a *new* offline Git view.

    Supply (history, extra_review_ids) pairs. A review has the recipient's
    previous choice as first parent, then any donor selections in this export.
    Full membership and external donor pins are still explicit in the metadata.
    """
    from graphlib import TopologicalSorter

    from .learning import _git_writer

    heads, files, parents, labels = {}, {}, {}, {}
    donors = {}
    for history, extra in histories:
        scope = identity(history.scope)
        branch = "selected/" + scope
        require(branch not in heads, "duplicate_scope")
        choices = history.history()
        require(choices, "unknown_choice")
        reviews = set(extra)
        local = set()
        for choice in choices:
            key = identity(choice)
            local.add(key)
            deps = [choice["previous"]] if choice["previous"] else []
            if choice["review"]:
                deps.append(choice["review"])
                reviews.add(choice["review"])
            release = history.get(choice["release_id"])
            unit = history.get(release["artifacts"][history.part])
            files[key] = dict(
                selection=choice,
                release=release,
                unit=unit,
                context=history.get(unit["context"]),
                **history.audit(choice),
            )
            parents[key] = deps
            labels[key] = f"{choice['subject']} {choice['action']} {key}"
        heads[branch] = identity(choices[-1])
        for key in sorted(reviews):
            review = history.get(key)
            change = history.get(review["change"])
            require(change["parent"] in local, "unknown_choice")
            release = history.get(change["candidate"])
            unit = history.get(release["artifacts"][history.part])
            how = history.get(change["method"])
            sources = [history.get(s["origin"]) for s in how["sources"]]
            files[key] = dict(
                review=review,
                change=change,
                release=release,
                method=how,
                unit=unit,
                origins=sources,
                context=history.get(unit["context"]),
            )
            parents[key] = [change["parent"]]
            donors[key] = [identity(x["selection"]) for x in sources]
            labels[key] = f"{history.scope['subject']} {how['kind']} review {key}"
            heads["reviews/" + key] = key
    require(heads, "unknown_choice")
    for key, sources in donors.items():
        parents[key].extend(k for k in sources if k in files)
    order = list(TopologicalSorter(parents).static_order())
    git, commit = _git_writer(destination, next(iter(heads)))
    saved = {}
    for key in order:
        saved[key] = commit(files[key], [saved[p] for p in parents[key]], labels[key])
    for branch, key in heads.items():
        git("update-ref", "refs/heads/" + branch, saved[key], "")
    git("fsck", "--full", "--strict")
    return {branch: saved[key] for branch, key in heads.items()}


def common_base(histories, tips):
    """Recover the closest shared portable state from trusted selection histories.

    Promote follows the local parent and the exact donor selections. Rollback
    follows the restored content, not discarded edits. A partial graph cannot
    establish independence. Multiple maximal ancestors require a new review.
    """
    parents, tables = {}, {}
    for h in histories:
        restored = {}
        for choice in h.history():
            key = identity(choice)
            require(key not in parents, "duplicate_scope")
            release = h.get(choice["release_id"])
            tables[key] = h.get(release["artifacts"][h.part])["portable"]
            if choice["action"] == "seed":
                parents[key] = set()
            elif choice["action"] == "rollback":
                require(choice["release_id"] in restored, "unavailable_rollback")
                parents[key] = {restored[choice["release_id"]]}
            else:
                change = h.get(h.get(choice["review"])["change"])
                method_record = h.get(change["method"])
                parents[key] = {choice["previous"]}
                for source in method_record["sources"]:
                    parents[key].add(identity(h.get(source["origin"])["selection"]))
            restored[choice["release_id"]] = key

    def reachable(tip):
        pending, visited = [tip], set()
        while pending:
            key = pending.pop()
            if key in visited:
                continue
            require(key in parents, "incomplete_history")
            visited.add(key)
            pending.extend(parents[key])
        return visited

    tips = list(tips)
    require(len(set(tips)) == len(tips) >= 2, "wrong_origin")
    shared = set.intersection(*(reachable(k) for k in tips))
    if not shared:
        return dict(selection=None, portable={})
    nearest = shared.difference(*(parents[k] for k in shared))
    require(len(nearest) == 1, "ambiguous_ancestor")
    key = nearest.pop()
    return dict(selection=key, portable=tables[key])
