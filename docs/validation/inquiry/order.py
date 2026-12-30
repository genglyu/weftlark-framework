"""Reference calculations on complete batches. No sensing or network simulation."""

from __future__ import annotations

import json
from collections import Counter

from .views import rows


def rank(n, origin=0, flip=()):
    # Walk away from this batch's origin. Preserve that order within each
    # priority class, including after a boundary correction.
    high, low = [], []
    for k in range(n):
        i = (k + origin) % n
        (high if (k % 2 == 0) != (i in flip) else low).append(i)
    return high + low


def allocate(needs, priority, slots, local=False, loss=()):
    """At each port only the first applicable request can own the vote."""
    remaining = dict(needs)
    held = {}
    history = []
    for slot in range(slots):
        before = sorted(held)
        votes = {}
        if local:
            votes.update(
                (q, q) for q, ports in remaining.items() if q in ports and q not in held
            )
        for q in priority:
            for p in remaining.get(q, ()):
                if p not in held:
                    votes.setdefault(p, q)
        started = sorted(
            q for q, ports in remaining.items() if all(votes.get(p) == q for p in ports)
        )
        occupied = []
        for q in started:
            for p in remaining.pop(q):
                occupied.append(p)
                if p in loss:
                    held[p] = q
        partial = sorted(votes.keys() - set(occupied))
        history.append(
            dict(
                slot=slot,
                votes=votes,
                started=started,
                before=before,
                occupied=sorted(occupied),
                orphan=partial,
                after=sorted(held),
            )
        )
    return history, held


def ring(n):
    return {i: (i, (i - 1) % n) for i in range(n)}


def fairness(root):
    census = json.loads((root / "data/fairness/batches.json").read_bytes())
    selected, details = {}, []
    for entry in census:
        n, slots, policy = (entry[k] for k in ("n", "slots", "policy"))
        eligible = ring(n)
        misses, streak, longest, wait = ([0] * n for _ in range(4))
        served = [0] * n
        samples = {e["batch"]: e for e in entry["examples"]}
        partial, later_started = Counter(), Counter()
        for batch in range(n):
            priority = rank(n, batch if policy == "rotate" else 0)
            history, _ = allocate(eligible, priority, slots)
            at = {q: h["slot"] for h in history for q in h["started"]}
            for step in history:
                # Attribute the tentative vote to the requesting member,
                # not necessarily the owner of the port.
                for p in step["orphan"]:
                    q = step["votes"][p]
                    partial[q] += 1
                    if q in at:
                        assert step["slot"] < at[q]
                        later_started[q] += 1
            if batch in samples:
                sample = samples[batch]
                assert sample["selected"] == [h["started"] for h in history]
                assert sample["missed"] == sorted(eligible.keys() - at.keys())
            for q in eligible:
                if q in at:
                    served[q] += 1
                    streak[q] = 0
                    wait[q] = max(wait[q], at[q])
                else:
                    misses[q] += 1
                    streak[q] += 1
                    longest[q] = max(longest[q], streak[q])
        assert entry["total"] == n * n and entry["completed"] == sum(served)
        assert entry["by_unit"] == misses
        assert min(misses) == entry["min_missed"] and max(misses) == entry["max_missed"]
        for i in eligible:
            details.append(
                dict(
                    size=n,
                    policy=policy,
                    slots=slots,
                    member=i,
                    requests=n,
                    started=served[i],
                    missed=misses[i],
                    longest_miss_streak=longest[i],
                    max_wait=wait[i] if served[i] else None,
                    max_unserved_slots=slots if misses[i] else None,
                    partial=partial[i],
                    partial_later_started=later_started[i],
                )
            )
        if n == 127:
            selected[f"{policy}_{slots}"] = dict(
                started=sum(served),
                partial=partial.total(),
                partial_later_started=later_started.total(),
                max_partial=max(partial.values()),
                min_missed=min(misses),
                max_missed=max(misses),
                max_streak=max(longest),
                never_started=[i for i in eligible if not served[i]],
                max_wait=max(wait),
                max_unserved_slots=slots if any(misses) else None,
            )
    return dict(
        configurations=len(census),
        batches=sum(e["n"] for e in census),
        requests=sum(e["total"] for e in census),
        size_127=selected,
    ), details


def correct(n, missing, origin, radius):
    """Find the nearest known idle position on either side of the seam."""
    left = (origin - 1) % n
    if n % 2 == 0 or left in missing or origin in missing:
        return set(), 0
    limit = min(radius, n // 2)
    ahead = min(((j - origin) % n for j in missing), default=n)
    behind = min(((left - j) % n for j in missing), default=n)
    distance = min(ahead, behind)
    if distance > limit:
        return set(), limit
    start = origin if ahead <= behind else origin - distance
    return {(start + i) % n for i in range(distance)}, distance


def served(n, questions, priority):
    # Count matching endpoints directly in two passes. Partial votes are
    # discarded only after all owners have expressed their preference.
    left = set(questions)
    for _ in range(2):
        first = {}
        for i in priority:
            if i in left:
                first.setdefault(i, i)
                first.setdefault((i - 1) % n, i)
        left -= {i for i in left if first[i] == i == first[(i - 1) % n]}
    return len(questions) - len(left)


def subsets(root):
    folder = root / "data"
    changes = {
        (x["size"], x["mask"], x["budget"]): x for x in rows(folder / "order/changes.jsonl")
    }
    summary = json.loads((folder / "order/summary.json").read_bytes())
    losses = Counter()
    masks = set()
    counts = Counter()
    for trial in rows(folder / "fairness/subsets.jsonl"):
        n, bits = trial["size"], trial["mask"]
        assert 3 <= n <= 12 and 0 <= bits < 1 << n
        masks.add((n, bits))
        active = {i for i in range(n) if bits >> i & 1}
        missing = set(range(n)) - active
        # With any hole the induced components are paths. Only the full
        # odd cycle needs a third matching for one final question.
        optimum = len(active) - int(not missing and n % 2 == 1)
        assert optimum == trial["best"] and len(active) == trial["requested"]
        assert trial["third"] == len(active) - trial["served"]
        for k in ("requested", "best", "served"):
            counts[k] += trial[k]
        for r in range(7):
            flips, distance = correct(n, missing, 0, r)
            service = served(n, active, rank(n, 0, flips))
            if not r:
                assert service == trial["served"]
            loss = optimum - service
            assert 0 <= loss <= optimum - trial["served"]
            losses[str(r)] += loss
            if trial["served"] < optimum:
                old = changes.pop((n, bits, r))
                assert (loss, distance, sorted(flips)) == (
                    old["loss"],
                    old["observed_radius"],
                    old["flip"],
                )
    assert not changes and losses == summary["loss"] and len(masks) == summary["cases"] == 8184
    samples = {}
    rotations = 0
    for x in summary["bigger"]:
        n, r = x["size"], x["radius"]
        holes = set(x["membership"])
        active = set(range(n)) - holes
        distance = []
        total = 0
        for i in range(n):
            flips, d = correct(n, holes, i, r)
            distance.append(d)
            total += served(n, active, rank(n, i, flips))
        assert x["rotations"] == n and x["optimum"] == n * min(len(active), 2 * (n // 2))
        assert (max(distance), sum(distance), total) == (
            x["max_search"],
            x["sum_search"],
            x["received"],
        )
        rotations += n
        if n == 127 and len(holes) == 4:
            samples[str(r)] = x["optimum"] - total
    return dict(
        masks=len(masks),
        totals=counts,
        missed_below_optimum=losses,
        bigger_rotations=rotations,
        size_127_four_idle=samples,
    )
