"""Independently replay all recorded choices and scores, then compare retained versions."""
import argparse
import hashlib
import json
from collections import Counter, defaultdict
from fractions import Fraction
from pathlib import Path

ARMS = ("round_robin", "immediate", "receipt", "achievement", "silent", "shadow")


def check(ok, where):
    if not ok:
        raise ValueError(f"inconsistent evidence at {where}")


def unique(pairs):
    row = dict(pairs)
    check(len(row) == len(pairs), "duplicate key")
    return row


def read(line):
    return json.loads(line, object_pairs_hook=unique)


def same(actual, expected):
    # Python would otherwise equate booleans and integers in nested records.
    return json.dumps(actual, sort_keys=True, allow_nan=False) == json.dumps(expected, sort_keys=True)


def rounded(n, d=10000):
    q, r = divmod(abs(n), d)
    return (-1 if n < 0 else 1) * (q + (2 * r >= d))


def succeeds(w, x, bias):
    return abs(bias - rounded(w * x)) <= 100


def validate(stations, direct):
    """Check disjoint positions and the declared support of the recorded draws."""
    check(set(stations) == set("ABC"), "stations")
    roles = [direct, stations["A"]["coach"], stations["B"]["coach"]]
    check(all(type(r) is int for r in roles) and sorted(roles) == [0, 1, 2], "roles")
    for name, st in stations.items():
        check(set(st) == {"k", "coach", "fixed", "train", "tests"}, name)
        slope = st["k"]
        if name == "C":
            check(slope is None and st["coach"] is None, name)
        else:
            check(type(slope) is int and 350 <= abs(slope) <= 650, name)
        train = st["train"]
        check(all(set(item) == {"fresh", "job"} for item in train), name)
        panels = [st["fixed"]] + [item["fresh"] for item in train]
        jobs = [item["job"] for item in train] + st["tests"]
        check(len(train) == 18 and len(st["tests"]) == 64, name)
        check(all(len(panel) == 16 and all(len(p) == 2 for p in panel) for panel in panels), name)
        seen = set()
        for x, bias, *_ in jobs + sum(panels, []):
            check(type(x) is type(bias) is int, name)
            check(0 < abs(x) <= 10000 and x not in seen, (name, x))
            seen.add(x)
            drift = 500 if slope is None else rounded(slope * x)
            check(abs((abs(bias) if slope is None else bias) - drift) <= 60, (name, x))
        for x, bias, readings in jobs:
            check(len(readings) == 3 and all(type(m) is int for m in readings), (name, x))
            for i, value in enumerate(readings):
                bound = 105 if i == direct else 150 if i == st["coach"] else 650
                check(abs(value - bias) <= bound, (name, x, i))


def rank(history, metric):
    """Only past calls, ordered by score, then fewer calls, then id."""
    def order(i):
        past = [row for row in history if row["helper"] == i]
        score = Fraction(sum(row[metric] for row in past), len(past)) if metric else 0
        return -score, len(past), i

    return min(range(3), key=order)


def learn(key, direct, fixed, train, route, records):
    arm = key["arm"]
    history, versions = [], [0]
    for n, item in enumerate(train, 1):
        if arm == "shadow":
            h = route[n - 1]
        elif arm == "round_robin":
            h = (n - 1) % 3
        else:
            metric = {"immediate": "served", "receipt": "lesson"}.get(arm, "credit")
            h = rank(history, None if n in (1, 2, 3, 4, 8, 12, 16) else metric)

        w = versions[-1]
        x, bias, readings = item["job"]
        m = None if h == direct or arm in ("silent", "shadow") else readings[h]
        delta = 0 if m is None else rounded(3000 * x * (m - rounded(w * x)), x*x + 4000000)
        candidate = min(800, max(-800, w + delta))
        passed, fields = [], {}
        for label, panel in (("fixed", fixed), ("fresh", item["fresh"])):
            for when, value in (("before", w), ("after", candidate)):
                good = {i for i, p in enumerate(panel) if succeeds(value, *p)}
                passed.append(good)
                fields[f"{label}_{when}"] = "".join("P" if i in good else "F" for i in range(16))
        a, b, c, d = passed
        keep = a < b and c < d
        loss = len(a - b) + len(c - d)
        credit = len(b - a) if keep else 0
        versions.append(candidate if keep else w)
        served = abs(bias - readings[h]) <= 100
        expected = dict(**key, step=n, helper=h, served=served, measurement=m, previous=w,
                        candidate=candidate, retained=versions[-1], adopted=keep, credit=credit,
                        loss=loss, **fields)
        check(same(next(records, None), expected), ("practice", key, n))
        history.append(dict(helper=h, lesson=m is not None, served=served, credit=credit, loss=loss))

    service = None if min(len(b if keep else a), len(d if keep else c)) >= 15 else rank(history, "served")
    choices = [row["helper"] for row in history]
    stats = Counter(train=len(history), served=sum(r["served"] for r in history),
                    lessons=sum(r["lesson"] for r in history), credit=sum(r["credit"] for r in history),
                    regressing_candidates=sum(r["loss"] > 0 for r in history), service_direct=service == direct)
    return versions, service, choices, stats


def compare(counts, before, after):
    counts.update(total=1, before=before, after=after, added=after and not before, lost=before and not after)


def evaluate(key, st, direct, route, practice, tests, post):
    versions, helper, choices, stats = learn(key, direct, st["fixed"], st["train"], route, practice)
    for half, ids in (("early", choices[:9]), ("late", choices[9:])):
        stats[half + "_direct"] = ids.count(direct)
        if st["coach"] is not None:
            stats[half + "_coach"] = ids.count(st["coach"])
    results = []
    w = versions[-1]
    for n, (x, bias, readings) in enumerate(st["tests"], 1):
        u = rounded(w * x)
        v = u if helper is None else readings[helper]
        initial, solo, team = (abs(bias - value) <= 100 for value in (0, u, v))
        expected = dict(**key, step=n, x=x, bias=bias, retained=w, command=u, initial=initial,
                        solo=solo, helper=helper, team_command=v, team=team)
        check(same(next(tests, None), expected), ("tests", key, n))
        stats.update(tests=1, initial=initial, solo=solo, added=solo and not initial,
                     lost=initial and not solo, help=helper is not None, team=team)
        results.append((solo, team))
        # These retrospective checks never change the training history or helper.
        if key["arm"] == "achievement":
            compare(post["midpoint"], succeeds(versions[9], x, bias), solo)
            compare(post["ever"], any(succeeds(t, x, bias) for t in versions), solo)
            compare(post["team_vs_solo"], solo, team)
    return choices, stats, results


def replay(path):
    report = read((path / "summary.json").read_text())
    names = ("worlds.jsonl", "practice.jsonl", "tests.jsonl")
    for name in (*names, "trial.py", "DESIGN.md"):
        source = path / name if name in names else Path(__file__).with_name(name)
        check(hashlib.sha256(source.read_bytes()).hexdigest() == report["sha256"][name], name)

    first, count = report["first"], report["count"]
    check(type(first) is type(count) is int and count > 0, "world range")
    totals = {arm: {s: Counter() for s in ("AB", "C")} for arm in ARMS}
    paired = {arm: Counter() for arm in ARMS if arm != "achievement"}
    posthoc = {s: defaultdict(Counter) for s in ("AB", "C")}
    with (path / names[0]).open() as f, (path / names[1]).open() as p, (path / names[2]).open() as t:
        worlds, practice, tests = map(read, f), map(read, p), map(read, t)
        for seed in range(first, first + count):
            data = next(worlds, None)
            check(data and set(data) == {"world", "stations", "direct", "results"}, seed)
            check(same(data["world"], seed), seed)
            stations, direct = data["stations"], data["direct"]
            validate(stations, direct)
            scores = {arm: {} for arm in ARMS}
            for name in "ABC":
                post = posthoc["C" if name == "C" else "AB"]
                route, outcomes = None, {}
                for arm in ARMS:
                    key = dict(world=seed, station=name, arm=arm)
                    choices, scores[arm][name], outcomes[arm] = evaluate(
                        key, stations[name], direct, route, practice, tests, post)
                    if arm == "achievement":
                        route = choices
                for arm in paired:
                    for (old, old_team), (now, team) in zip(outcomes[arm], outcomes["achievement"]):
                        compare(post["solo_vs_" + arm], old, now)
                        compare(post["team_vs_" + arm], old_team, team)

            check(same(scores, data["results"]), ("world scores", seed))
            for arm in ARMS:
                for group, total in totals[arm].items():
                    for name in group:
                        total.update(scores[arm][name])
                    total["worlds_with_loss"] += any(scores[arm][name]["lost"] for name in group)
                if arm in paired:
                    d = sum(scores["achievement"][s]["solo"] - scores[arm][s]["solo"] for s in "AB")
                    paired[arm].update(delta=d, win=int(d > 0), tie=int(d == 0), lose=int(d < 0))
        end = object()
        check(all(next(it, end) is end for it in (worlds, practice, tests)), "extra rows")
    for result in paired.values():
        result["better"] = result["delta"] > 0 and result["win"] > result["lose"]
    supported = all(paired[arm]["better"] for arm in ("round_robin", "immediate", "receipt"))
    for key, value in (("totals", totals), ("paired", paired), ("supported", supported)):
        check(same(report[key], value), key)
    return dict(first=first, count=count, totals=totals, paired=paired, supported=supported, posthoc=posthoc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    print(json.dumps(replay(parser.parse_args().folder), sort_keys=True, indent=2))
