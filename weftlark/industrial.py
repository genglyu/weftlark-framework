"""Industrial AGV profile. Offline qualification and a deterministic behavior tree.

An independent approval authority owns its decisions. No implicit acceptance,
online adaptation, resource-based shortcut or device access is provided.
"""

import os

from .collective import CollectiveHistory
from .learning import identity
from .lock import TOKEN, digest, require

# An ordered fallback tree. The first child is a sequence. Any failed or
# unknown leaf invokes the second child (retain), without further progression.
SEQUENCE = (
    "order",
    "authorized",
    "fresh",
    "reserved",
    "interlocked",
    "observe",
    "propose",
    "authorized",
    "fresh",
    "reserved",
    "interlocked",
    "commit",
    "acknowledged",
    "effect",
    "verified",
    "clearance",
)


def cycle(check, act, retain):
    """Tick one synchronous transaction. True means explicitly confirmed.

    'retain' requests the platform's local hold/review procedure. Its return
    cannot prove standstill or release an occupied area. On a new tick the
    caller must account for any outstanding command before issuing another.
    """
    visited = []
    for name in SEQUENCE:
        visited.append(name)
        leaf = act if name in ("observe", "propose", "commit", "effect") else check
        try:
            ok = leaf(name)
        except Exception:
            retain(name)
            raise
        if ok is not True:
            retain(name)
            return {"status": "held", "at": name, "visited": visited}
    return {"status": "complete", "at": None, "visited": visited}


class IndustrialHistory(CollectiveHistory):
    """Only a reviewed planner under a pinned behavior tree can be selected.

    lookup(request_digest) must return the current *independently supplied*
    approval digest or None. Authenticate reviewers and protect the approval
    ledger outside this library. In particular, never trust a candidate's own
    approval string, Git branch, score or an old cached decision.
    """

    def __init__(self, *args, tree, policy: bytes, lookup, **kwargs):
        super().__init__(*args, part="planner", **kwargs)
        self.tree = tree
        self.policy = self.archive.put(policy)
        self._profile.update(industrial="1", tree=tree, policy=self.policy)
        self.lookup = lookup

    def _request(self, selection):
        release = self.get(selection["release_id"])
        require(release["artifacts"]["skill"] == self.tree, "wrong_tree")
        self.archive.read(self.tree)
        self.archive.read(self.policy)
        ctx = self._current()
        self._unit(release, ctx)
        return dict(
            industrial="1",
            selection=identity(selection),
            context=identity(ctx),
            policy=self.policy,
            tree=self.tree,
            world=ctx["world"],
        )

    def request(self, packet, **pins):
        """Prepare a case for an external reviewer. There is no approval side effect."""
        checked = self.validate(packet, **pins)
        selection = checked["selection"]
        # Retain the exact choice and evidence while the default stays unchanged.
        self.store(selection)
        return self.store(self._request(selection))

    def _approved(self, selection):
        request = identity(self._request(selection))
        require(self.lookup is not None, "approval_required")
        pin = self.lookup(request)
        require(pin is not None, "approval_required")
        require(identity(self.get(request)) == request, "wrong_approval")
        approval = self.get(pin)
        require(
            set(approval) == {"request", "reviewer", "verdict", "report"}
            and identity(approval) == pin
            and approval["request"] == request,
            "wrong_approval",
        )
        require(approval["verdict"] == "approve", "approval_denied")
        who = approval["reviewer"]
        require(isinstance(who, str) and TOKEN.fullmatch(who), "wrong_approval")
        if selection["review"]:
            review = self.get(selection["review"])
            change = self.get(review["change"])
            require(who not in (change["author"], review["reviewer"]), "self_approval")
        self.archive.read(approval["report"])
        require(self.lookup(request) == pin, "approval_revoked")
        require(identity(self._request(selection)) == request, "wrong_context")
        return pin

    def _approval_link(self, selection):
        return self.links / ("approval-" + identity(selection))

    def _before_publish(self, selection):
        pin = self._approved(selection)
        link = self._approval_link(selection)
        try:
            os.link(self.archive.root / pin, link)
        except FileExistsError:
            require(digest(link.read_bytes()) == pin, "wrong_approval")

    def audit(self, selection):
        """Historical decision, even after withdrawal. Never grants current use."""
        approval = self.get(digest(self._approval_link(selection).read_bytes()))
        request = self.get(approval["request"])
        require(request["selection"] == identity(selection), "wrong_approval")
        return dict(approval=approval, request=request)

    def selected(self):
        active = super().selected()
        pin = self._approved(active["selection"])
        require(
            digest(self._approval_link(active["selection"]).read_bytes()) == pin,
            "wrong_approval",
        )
        require(self.history()[-1] == active["selection"], "stale_selection")
        return active
