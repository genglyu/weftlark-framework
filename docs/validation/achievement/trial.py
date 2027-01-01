"""Paired synthetic placement study. See DESIGN.md for the pre-run decisions."""

import argparse
from collections import Counter
from fractions import Fraction
import hashlib
import json
from pathlib import Path
from random import Random

ARMS = ("round_robin", "immediate", "receipt", "achievement", "silent", "shadow")
HELPERS = range(3)
FIXED, STEPS, TESTS = 16, 18, 64
POSITIONS = (*range(-10000, 0), *range(1, 10001))


def nearest(n, d):
    return (1 if n >= 0 else -1) * ((2 * abs(n) + d) // (2 * d))


def command(w, x):
    return nearest(w * x, 10000)


def propose(w, x, measurement):
    if measurement is None:
        return w
    delta = nearest(3 * (measurement - command(w, x)) * x * 10000, 10 * (x*x + 2000**2))
    return max(-800, min(800, w + delta))


def inspect(w, panel):
    return "".join("P" if abs(bias - command(w, x)) <= 100 else "F" for x, bias in panel)


def improves(before, after):
    return before != after and all(a != "P" or b == "P" for a, b in zip(before, after))


def station_data(rng, direct, coach):
    k = rng.choice((-1, 1)) * rng.randint(350, 650) if coach is not None else None
    xs = iter(rng.sample(POSITIONS, FIXED + STEPS * (1 + FIXED) + TESTS))

    def sample():
        x = next(xs)
        drift = command(k, x) if k is not None else rng.choice((-500, 500))
        return x, drift + rng.randint(-60, 60)

    def job():
        x, bias = sample()
        noise = [105 if i == direct else 150 if i == coach else 650 for i in HELPERS]
        return x, bias, [bias + rng.randint(-n, n) for n in noise]

    fixed = [sample() for _ in range(FIXED)]
    train = [dict(job=job(), fresh=[sample() for _ in range(FIXED)]) for _ in range(STEPS)]
    return dict(k=k, coach=coach, fixed=fixed, train=train, tests=[job() for _ in range(TESTS)])


def best(calls, scores):
    return max(HELPERS, key=lambda i: (Fraction(scores[i], calls[i]), -calls[i], -i))


def choose(arm, step, calls, scores, shadow):
    if arm == "shadow":
        return shadow[step - 1]
    if arm == "round_robin":
        return (step - 1) % 3
    if step <= 3 or step % 4 == 0:
        return min(HELPERS, key=calls.__getitem__)
    return best(calls, scores["achievement" if arm == "silent" else arm])


def learn(key, direct, fixed, train, shadow, out):
    arm = key["arm"]
    calls = [0] * 3
    scores = {name: [0] * 3 for name in ("achievement", "receipt", "immediate")}
    route = []
    w = 0
    baseline = inspect(w, fixed).count("P")
    regressions = 0
    for step, row in enumerate(train, 1):
        helper = choose(arm, step, calls, scores, shadow)
        route.append(helper)
        x, bias, readings = row["job"]
        served = abs(readings[helper] - bias) <= 100
        silent = helper == direct or arm in ("silent", "shadow")
        measurement = None if silent else readings[helper]
        candidate = propose(w, x, measurement)
        before, after = inspect(w, fixed), inspect(candidate, fixed)
        old, new = inspect(w, row["fresh"]), inspect(candidate, row["fresh"])
        adopted = improves(before, after) and improves(old, new)
        loss = sum(a == "P" and b == "F" for a, b in zip(before + old, after + new))
        regressions += loss > 0
        credit = after.count("P") - before.count("P") if adopted else 0
        retained = candidate if adopted else w
        calls[helper] += 1
        scores["achievement"][helper] += credit
        scores["receipt"][helper] += measurement is not None
        scores["immediate"][helper] += served
        write(out, dict(**key, step=step, helper=helper, served=served, measurement=measurement,
                        previous=w, candidate=candidate, retained=retained, adopted=adopted,
                        credit=credit, loss=loss, fixed_before=before, fixed_after=after,
                        fresh_before=old, fresh_after=new))
        w = retained

    fixed_passed = (after if adopted else before).count("P")
    fresh_passed = (new if adopted else old).count("P")
    assert fixed_passed == baseline + sum(scores["achievement"])
    service = None if min(fixed_passed, fresh_passed) >= 15 else best(calls, scores["immediate"])
    stats = Counter(train=len(route), served=sum(scores["immediate"]), lessons=sum(scores["receipt"]),
                    credit=sum(scores["achievement"]), regressing_candidates=regressions)
    return w, service, route, stats


def test(key, w, service, tests, out):
    stats = Counter()
    for step, (x, bias, readings) in enumerate(tests, 1):
        initial = abs(bias) <= 100
        u = command(w, x)
        solo = abs(bias - u) <= 100
        team_u = u if service is None else readings[service]
        team = abs(bias - team_u) <= 100
        write(out, dict(**key, step=step, x=x, bias=bias, retained=w, command=u, initial=initial,
                        solo=solo, helper=service, team_command=team_u, team=team))
        stats.update(tests=1, initial=initial, solo=solo, added=solo and not initial,
                     lost=initial and not solo, help=service is not None, team=team)
    assert stats["initial"] + stats["added"] - stats["lost"] == stats["solo"]
    return stats


def run_world(seed, worlds, practice, tests):
    rng = Random(seed)
    direct, a, b = rng.sample(HELPERS, 3)
    stations, results = {}, {arm: {} for arm in ARMS}
    for name, coach in zip("ABC", (a, b, None)):
        data = stations[name] = station_data(rng, direct, coach)
        shadow = None
        for arm in ARMS:
            key = dict(world=seed, station=name, arm=arm)
            w, service, route, scores = learn(key, direct, data["fixed"], data["train"], shadow, practice)
            if arm == "achievement":
                shadow = route
            if arm == "shadow":
                assert route == shadow and scores["served"] == results["achievement"][name]["served"]
            scores.update(test(key, w, service, data["tests"], tests))
            for part, choices in (("early", route[:STEPS//2]), ("late", route[STEPS//2:])):
                scores[part + "_direct"] = choices.count(direct)
                if coach is not None:
                    scores[part + "_coach"] = choices.count(coach)
            scores["service_direct"] = service == direct
            results[arm][name] = scores
    write(worlds, dict(world=seed, direct=direct, stations=stations, results=results))
    return results


def summarize(rows):
    totals, paired = {}, {}
    for arm in ARMS:
        totals[arm] = {}
        for names in ("AB", "C"):
            scores = Counter()
            for row in rows:
                for name in names:
                    scores.update(row[arm][name])
                scores["worlds_with_loss"] += any(row[arm][name]["lost"] for name in names)
            totals[arm][names] = scores
        if arm != "achievement":
            diffs = [sum(row["achievement"][n]["solo"] - row[arm][n]["solo"] for n in "AB")
                     for row in rows]
            win = sum(d > 0 for d in diffs)
            lose = sum(d < 0 for d in diffs)
            paired[arm] = dict(win=win, tie=diffs.count(0), lose=lose, delta=sum(diffs),
                               better=sum(diffs) > 0 and win > lose)
    supported = all(paired[a]["better"] for a in ("round_robin", "immediate", "receipt"))
    return dict(totals=totals, paired=paired, supported=supported)


def write(out, row):
    print(json.dumps(row, separators=(",", ":")), file=out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New output directory")
    parser.add_argument("--first", type=int, default=734000)
    parser.add_argument("--count", type=int, default=96)
    args = parser.parse_args()
    if args.count < 1:
        parser.error("count must be positive")
    path = args.output
    path.mkdir(parents=True, exist_ok=False)
    with (path / "worlds.jsonl").open("x") as worlds, (path / "practice.jsonl").open("x") as practice, \
            (path / "tests.jsonl").open("x") as tests:
        rows = [run_world(s, worlds, practice, tests) for s in range(args.first, args.first + args.count)]
    report = summarize(rows)
    report.update(first=args.first, count=args.count)
    files = [Path(__file__), Path(__file__).with_name("DESIGN.md"), *path.glob("*.jsonl")]
    report["sha256"] = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in files}
    (path / "summary.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(json.dumps(report["paired"], indent=2))


if __name__ == "__main__":
    main()
