"""Independent event scorer. Never called inside a local allocation decision."""

from collections import Counter, defaultdict

from weftlark.lock import require


def audit(model, radius, events, rounds, jobs):
    """Derive ownership from event identities, not the producer's book or success counter."""
    users = defaultdict(set)
    network = Counter()
    receipts = set()
    complete = Counter()
    held = set()
    assists = 0
    adaptive = radius == "demand"
    if adaptive:
        radius = 2
    next_tick = Counter()
    for e in events:
        s = e["site"]
        i = e["inspector"]
        tick = e["slot"]
        path = e["path"]
        require(
            0 <= tick < rounds and 0 <= s < model.size and 0 <= i < model.size, "outside_plant"
        )
        require(e["gate"] == s // 2 and i not in model.disabled, "invalid_binding")
        require(
            path[0] == s and path[-1] == i and len(set(path)) == len(path) <= radius + 1,
            "bad_path",
        )
        for a, b in zip(path[:-1], path[1:], strict=True):
            require(0 <= b < model.size and abs(a - b) in (1, model.size - 1), "non_neighbor")
            require(model.scene != "partition" or a // 2 == b // 2, "partition_violation")
        require(s not in held and complete[s] == e["job"] < jobs, "duplicate_job")
        require(tick - next_tick[s] == e["wait"] >= 0, "wrong_order")
        if adaptive:
            require(e["wait"] >= len(path) - 1, "early_expansion")
        next_tick[s] = tick + 1
        require(e["pin"] not in receipts, "duplicate_mission")
        receipts.add(e["pin"])
        lost = model.lost == s and e["job"] == 0
        require(
            e["held"] is lost and e["result"] == ("unknown" if lost else "pass"), "wrong_result"
        )
        require(e["cleared"] == (None if lost else tick * 10 + 5), "wrong_clearance")
        # A missing release covers this and every remaining slot, not just the first one.
        for k in range(tick, rounds if lost else tick + 1):
            resources = {("agv", s), ("mcr", i), ("bay", s // 2)}
            require(not users[k].intersection(resources), "overlap")
            users[k].update(resources)
        if lost:
            held.add(s)
        else:
            complete[s] += 1
        assists += i != s
        network[len(path) - 1] += 1
    done = sum(complete.values())
    if model.lost is not None:
        require(held == {model.lost}, "missing_stress")
    demand = model.size * jobs
    require(done + len(held) == len(events) <= demand, "wrong_total")
    # Optimistic reachability bound. Ignore competition, order and waiting here.
    unreachable = blocked = other = 0
    for cell in range(model.size):
        remaining = jobs - complete[cell] - int(cell in held)
        if not remaining:
            continue
        if any(cell // 2 == k // 2 for k in held):
            blocked += remaining
            continue
        possible = {(cell + d) % model.size for d in range(-radius, radius + 1)}
        if model.scene == "partition":
            possible = {k for k in possible if k // 2 == cell // 2}
        if possible.issubset(model.disabled):
            unreachable += remaining
        else:
            other += remaining
    require(unreachable + blocked + other == demand - len(events), "unaccounted")
    return dict(
        demand=demand,
        completed=done,
        held=len(held),
        unstarted=demand - len(events),
        unreachable=unreachable,
        blocked=blocked,
        other=other,
        assists=assists,
        two_hop=network[2],
        last_slot=max((e["slot"] for e in events), default=-1),
        max_wait=max((e["wait"] for e in events), default=0),
    )
