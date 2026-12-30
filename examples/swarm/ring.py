"""Synchronous local auctions on a ring. Only the grader may pool independent decisions."""

from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from random import Random

from examples.swarm.cell import PAIRS, ZERO, lineup, survey
from weftlark.lock import require
from weftlark.mission import Book, Finding

ROUNDS = 12
JOBS = 3
SIZES = (1, 4, 16, 64, 256)
SCENES = ("normal", "scattered", "cluster", "partition", "missing")
SEEDS = range(73100, 73108)
RADII = (0, 1, 2)


@dataclass(frozen=True)
class Setup:
    size: int
    seed: int
    scene: str
    disabled: frozenset[int]
    lost: int | None

    @classmethod
    def create(cls, size, seed, scene):
        require(size in SIZES and scene in SCENES, "bad_fixture")
        rng = Random(seed)
        start = rng.randrange(size)
        off = max(1, size // 4)
        disabled = ()
        if scene in ("scattered", "partition"):
            disabled = rng.sample(range(size), off)
        if scene == "cluster":
            disabled = [(start + k) % size for k in range(off)]
        return cls(
            size, seed, scene, frozenset(disabled), start if scene == "missing" else None
        )

    def neighbors(self, cell):
        candidates = {(cell + s) % self.size for s in (-1, 1)} - {cell}
        if self.scene == "partition":
            candidates = {p for p in candidates if p // 2 == cell // 2}
        return sorted(candidates)


@dataclass(frozen=True)
class Request:
    site: int
    job: int
    since: int
    path: tuple[int, ...]
    limit: int = 2

    @property
    def hops(self):
        return len(self.path) - 1

    @property
    def inspector(self):
        return self.path[-1]


def discover(model, requests, radius, cost):
    """Hop-limited forwarding. Count duplicates on the links, deduplicate on arrival."""
    inbox = defaultdict(dict)
    frontier = requests
    for depth in range(radius + 1):
        next_hop = []
        for req in sorted(frontier, key=lambda r: r.path):
            messages = inbox[req.inspector]
            if req.site in messages:
                continue
            messages[req.site] = req
            if depth < min(radius, req.limit):
                for near in model.neighbors(req.inspector):
                    if near in req.path:
                        continue
                    next_hop.append(replace(req, path=(*req.path, near)))
                    cost["requests"] += 1
        frontier = next_hop
    return inbox


def offer(messages):
    """The MCR sees only messages that have reached this node."""
    return min(messages, key=lambda q: (q.since, q.hops, q.site))


def elect(bids):
    """One local station, then one resource owner per pair of stations."""
    return min(bids, key=lambda q: (q.since, q.hops, q.site, q.inspector))


def roster(site, inspector):
    """Concrete prequalified set, including the host-specific calibration version."""
    base = lineup()

    def assign(part):
        if part.children:
            return replace(
                part,
                subject=f"{part.subject}.{site}",
                children=tuple(assign(k) for k in part.children),
            )
        home = inspector if part.subject == "C" else site
        return replace(
            part,
            subject=f"{part.subject}.{home}",
            lane=f"{part.lane}.{home}",
            selection=f"{part.selection}.fit.{home}",
        )

    return assign(base.root)


def cell_trial(book, plan, slot, lost):
    """Synthetic verdicts only. No Scope writes or physical motion in this scale study."""
    start = 10 * slot
    r = book.reserve(plan, start)

    def record(name, t):
        f = Finding(r.pin, name, r.parts[name].assessor, t, t, "pass")
        book.record(r, f, t)

    for lane in ZERO:
        record(lane, start + 1)
    for name, _, _ in PAIRS:
        record(name, start + 2)
    if not lost:
        record("line", start + 3)
    book.retire(r, start + 4)
    if not lost:
        book.release(r, survey(r, start + 5), start + 5)
    return r


@dataclass(frozen=True)
class Blocked:
    run: str
    gate: int
    target: int
    slot: int
    arrives: int


class Station:
    def __init__(self, site, size, run):
        self.site = site
        self.waiting_since = 0
        self.job = 0
        self.scope = 0
        self.held = False
        self.gate_blocked = False
        self.run = run
        self.owner = f"station.{site}"
        self.gate = site // 2
        # Full qualification happens before advertising. No new team can approve itself.
        self.approved = {i: roster(site, i) for i in {(site + k) % size for k in range(-2, 3)}}
        self.book = Book(self.owner, "slot", self.qualified)

    def qualified(self, plan):
        return (
            plan.run == self.run
            and plan.map_version == "floor.4"
            and plan.policy == "tree.1"
            and plan.task == f"batch.{self.site}"
            and plan.generation == self.job + 1
            and plan.shared == (f"gate.{self.gate}",)
            and plan.root in self.approved.values()
        )

    def observe_block(self, message, tick):
        if (
            message.run == self.run
            and message.target == self.site
            and message.gate == self.gate
            and 0 <= message.slot < message.arrives <= tick
        ):
            self.gate_blocked = True

    def next_job(self, adaptive=False):
        if self.held or self.gate_blocked or self.job == JOBS:
            return None
        return Request(
            self.site, self.job, self.waiting_since, (self.site,), self.scope if adaptive else 2
        )

    def execute(self, req, slot, lost):
        require(
            req.site == self.site
            and self.job == req.job
            and not self.held
            and not self.gate_blocked
            and self.job < JOBS,
            "wrong_ticket",
        )
        require(req.inspector in self.approved, "unreviewed_team")
        plan = replace(
            lineup(self.run),
            clock="slot",
            task=f"batch.{self.site}",
            generation=self.job + 1,
            owner=self.owner,
            shared=(f"gate.{self.gate}",),
            root=self.approved[req.inspector],
            start=10 * slot,
            deadline=10 * slot + 9,
        )
        r = cell_trial(self.book, plan, slot, lost)
        self.held = r.cleared is None
        if not self.held:
            require(r.outcome() == "pass", "unexpected_job_failure")
            self.job += 1
            self.scope = 0
            self.waiting_since = slot + 1
        return dict(
            slot=slot,
            site=self.site,
            job=req.job,
            inspector=req.inspector,
            gate=self.gate,
            path=list(req.path),
            wait=slot - req.since,
            pin=r.pin,
            result=r.outcome(),
            held=self.held,
            cleared=r.cleared,
        )


def run_name(m, radius):
    return f"ring.{m.size}.{m.seed}.{m.scene}.{radius}"


def simulate(m, radius, *, reverse=False, feedback=None):
    """Independent synchronous inboxes. No read of a pooled schedule or future result."""
    require(radius in RADII or radius == "demand", "bad_radius")
    adaptive = radius == "demand"
    run = run_name(m, radius)
    require(feedback in (None, 1, 3), "bad_delay")
    if feedback is not None:
        run += f".feedback.{feedback}"
    mailbox = defaultdict(list)
    order = tuple(range(m.size))
    if reverse:
        order = order[::-1]
    stations = {s: Station(s, m.size, run) for s in order}
    retained_arms = set()
    retained_gates = set()
    counts = Counter()
    events = []
    for tick in range(ROUNDS):
        for message in mailbox[tick]:
            stations[message.target].observe_block(message, tick)
            counts["blocked_reports"] += 1
        requests = [req for s in order if (req := stations[s].next_job(adaptive)) is not None]
        if not requests:
            break
        inbox = discover(m, requests, 2 if adaptive else radius, counts)
        bids = defaultdict(list)
        for robot in order:
            if robot in retained_arms or robot in m.disabled or not inbox[robot]:
                continue
            bid = offer(inbox[robot].values())
            bids[bid.site].append(bid)
            counts["bids"] += bid.hops
        if adaptive:
            for req in requests:
                if req.site not in bids:
                    stations[req.site].scope = min(2, req.limit + 1)
        proposals = defaultdict(list)
        for site, options in bids.items():
            best = elect(options)
            # A proposal is revocable. It does not reserve a lane or authorize a write.
            proposals[site // 2].append(best)
            counts["gate_requests"] += 1
        for gate, options in proposals.items():
            if gate in retained_gates:
                continue
            winner = elect(options)
            counts["gate_replies"] += 1
            counts["accepts"] += winner.hops
            event = stations[winner.site].execute(
                winner, tick, lost=m.lost == winner.site and winner.job == 0
            )
            if event["held"]:
                retained_arms.add(winner.inspector)
                retained_gates.add(gate)
                if feedback is not None and m.size > 1:
                    other = winner.site ^ 1
                    msg = Blocked(run, gate, other, tick, tick + feedback)
                    mailbox[msg.arrives].append(msg)
            events.append(event)
    events.sort(key=lambda e: (e["slot"], e["site"]))
    counts["station_messages"] = counts["gate_requests"] + counts["gate_replies"]
    counts["hop_messages"] = counts["requests"] + counts["bids"] + counts["accepts"]
    return events, counts
