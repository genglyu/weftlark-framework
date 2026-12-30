"""Reconstruct archived proposals from saved routes, without sampling new faults."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from operator import itemgetter

from .order import allocate, rank
from .views import combine, packed, rows

KEY = itemgetter("size", "scenario", "method", "lag", "timing")
TOTALS = "success unresolved held reads hops partial borrowed first second".split()


def routes(room, method):
    if not room["zone"]:
        return [], "upstream"
    paths = []
    for eye, link, via, port in (
        ("D", "home_link", "A", room["target"]),
        ("E", "neighbor_link", "B", room["upstream"]),
    ):
        if not room[eye] or (eye == "E" and (method == "own" or not room["between"])):
            continue
        if room[link]:
            path = [eye, "C"]
        elif method == "relay" and room["relay"]:
            path = [eye, via, "C"]
        else:
            continue
        paths.append(dict(path=path, source=port, role=eye, target=room["target"]))
    count = 2 if room["aperture"] == "screen" else 1
    if len(paths) < count:
        return [], "incomplete_route" if count == 2 else "no_observer"
    return paths[:count], "not_reserved"


def check_trace(row, trace, scenes, measured, fixed):
    n, _, method, lag, mode = KEY(row)
    asks, reasons = {}, {}
    for i, room in enumerate(trace["rooms"]):
        assert (room["target"], room["upstream"]) == (i, (i - 1) % n)
        asks[i], reasons[i] = routes(room, method)
    needs = {i: [m["source"] for m in paths] for i, paths in asks.items() if paths}
    steps, held = allocate(needs, rank(n), 2, method == "owner_first", trace["loss"])
    assert [{k: v for k, v in s.items() if k != "votes"} for s in steps] == trace["slots"]
    assert {str(p): q for p, q in held.items()} == trace["claims"]
    at = {q: s["slot"] for s in steps for q in s["started"]}
    assert (len(steps[0]["started"]), len(steps[1]["started"])) == (row["first"], row["second"])
    assert len(held) == row["held"] and sum(len(s["orphan"]) for s in steps) == row["partial"]
    attempts = sum(len(ports) * (1 if at.get(i) == 0 else 2) for i, ports in needs.items())
    assert attempts == row["requests"]
    reads, borrowed, hops = 0, 0, 0
    assert len(trace["replies"]) == len(set(trace["cases"])) == n
    for i, reply in enumerate(trace["replies"]):
        assert reply["attempt"] == at.get(i)
        paths = asks[i] if i in at else []
        assert reply["asked"] == paths
        room = trace["rooms"][i]
        case = trace["cases"][i]
        views = scenes[case][room["aperture"]]
        labels, arrivals = [], []
        for msg in paths:
            reads += 1
            borrowed += msg["source"] != i
            links = len(msg["path"]) - 1
            hops += links
            eye = msg["role"]
            if eye == "E" and room["copy"]:
                continue
            labels.append(eye)
            arrivals.append(fixed[eye] + links * lag + (links - 1) * fixed["relay"])
        assert reply["roots"] == labels
        if len(labels) < len(paths):
            reasons[i] = "wrong_origin"
        elif paths:
            if not room["continuous"]:
                reasons[i] = "gap"
            elif max(arrivals) + fixed["merge"] > fixed["ready_by"]:
                reasons[i] = "late"
            elif mode and not measured[case, mode]["usable"]:
                reasons[i] = "measured_unavailable"
            else:
                reasons[i] = combine(*(views[k] for k in labels))
        assert reasons[i] == reply["outcome"]
    assert Counter(reasons.values()) == row["reasons"]
    assert (reads, borrowed, hops) == (row["reads"], row["borrowed"], row["hops"])


def audit(root, scenes, measured):
    cfg = json.loads((root / "inputs/ring.json").read_bytes())
    fixed = cfg["fixed_time_ms"]
    folder = root / "data/ring"
    groups = defaultdict(Counter)
    seeds = defaultdict(set)
    samples = {}
    trials, traces, questions = 0, 0, 0
    for row in rows(folder / "results.jsonl"):
        key = KEY(row)
        n, condition, method, lag, mode = key
        assert row["success"] == row["reasons"].get("seen", 0)
        assert row["success"] + row["unresolved"] == sum(row["reasons"].values()) == n
        assert row["success"] <= row["first"] + row["second"] <= n
        assert row["requests"] >= row["reads"] + row["partial"]
        assert row["seed"] not in seeds[key]
        seeds[key].add(row["seed"])
        groups[key].update(n=1, requests_total=n)
        groups[key].update({k: row[k] for k in TOTALS})
        trials += 1
        questions += n
        if row["seed"] == cfg["seeds"][0] and lag == fixed["hop"]:
            name = f"measured-{mode}" if mode else f"{n}-{condition}-{method}"
            trace = packed(folder / f"examples/{name}.json.gz")
            check_trace(row, trace, scenes, measured, fixed)
            traces += 1
            if (
                n == 128
                and not mode
                and (condition, method)
                in (
                    ("all_screen", "owner_first"),
                    ("all_screen", "consistent"),
                    ("no_return", "consistent"),
                )
            ):
                samples[name] = trace
    assert (trials, questions, traces, len(groups)) == (1010, 70400, 122, 128)
    summary = {}
    start, end = cfg["seeds"]
    for ref in json.loads((folder / "groups.json").read_bytes()):
        key = KEY(ref)
        n, condition, method, lag, mode = key
        assert seeds[key] == ({start} if mode else set(range(start, end + 1)))
        sums = groups.pop(key)
        assert all(ref[k] == v for k, v in sums.items())
        if (
            n == 128
            and not mode
            and lag == 20
            and (
                (
                    method == "consistent"
                    and condition in {"all_screen", "no_return", "copy", "interrupted"}
                )
                or (condition == "all_screen" and method == "owner_first")
            )
        ):
            summary[f"{condition}_{method}"] = sums
    assert not groups
    return dict(
        trials=trials,
        questions=questions,
        full_traces=traces,
        groups=len(seeds),
        size_128=summary,
    ), samples
