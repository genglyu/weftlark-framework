"""Post-run sensitivity to the first three measurements in the placement study."""

import argparse
from collections import Counter, defaultdict
from copy import deepcopy
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
from random import Random

import trial

ARMS = ("achievement", "immediate", "receipt")
SCORES = {"achievement": "credit", "immediate": "served", "receipt": "measurement"}


def replace_first_three(data, direct, rng):
    """Initial exploration always visits 0, 1, 2. Keep all other readings paired."""
    train = deepcopy(data["train"])
    readings = []
    for i in trial.HELPERS:
        x, bias, available = train[i]["job"]
        bound = 105 if i == direct else 150 if i == data["coach"] else 650
        measured = bias + rng.randint(-bound, bound)
        readings.append([available[i], measured])
        available[i] = measured
    return train, readings


def replay(key, data, direct, train, original=None):
    log = StringIO()
    w, service, route, _ = trial.learn(key, direct, data["fixed"], train, None, log)
    rows = list(map(json.loads, log.getvalue().splitlines()))
    assert route[:3] == [0, 1, 2]
    if original is not None:
        assert rows == original
    # This is a hypothetical training choice with exploration disabled.
    # Test-time service is decided separately by trial.learn.
    field = SCORES[key["arm"]]
    score = [0, 0, 0]
    for row in rows:
        score[row["helper"]] += row[field] is not None if field == "measurement" else row[field]
    calls = [route.count(i) for i in trial.HELPERS]
    suggestion = trial.best(calls, score)
    results = StringIO()
    stats = trial.test(key, w, service, data["tests"], results)
    solo = "".join("P" if t["solo"] else "F" for t in map(json.loads, results.getvalue().splitlines()))
    assert solo.count("P") == stats["solo"]
    return dict(w=w, route=route, calls=calls, score=score, suggestion=suggestion, solo=solo)


def compare(a, b, direct, coach):
    late_a, late_b = a["route"][9:], b["route"][9:]
    changes = sum(x != y for x, y in zip(late_a, late_b))
    different = a["suggestion"] != b["suggestion"]
    same_w = a["w"] == b["w"]
    before, after = a["solo"], b["solo"]
    delta = after.count("P") - before.count("P")
    gained = sum(x == "F" and y == "P" for x, y in zip(before, after))
    lost = sum(x == "P" and y == "F" for x, y in zip(before, after))
    assert delta == gained - lost
    counts = Counter(pairs=1, late_choices=len(late_a), late_swaps=changes,
                     route_changed=changes > 0, suggestion_changed=different, same_w=same_w,
                     suggestion_changed_same_w=different and same_w, changed_w=not same_w,
                     tests=len(before), gained=gained, lost=lost, wins=delta > 0, ties=delta == 0,
                     losses=delta < 0, solo_before=before.count("P"), solo_after=after.count("P"))
    for label, role in (("direct", direct), ("coach", coach)):
        if role is not None:
            for phase, run in (("before", a), ("after", b)):
                counts[f"late_{label}_{phase}"] = run["route"][9:].count(role)
                counts[f"suggest_{label}_{phase}"] = run["suggestion"] == role
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Output of the default trial.py run")
    parser.add_argument("output", type=Path, help="New directory for paired comparisons")
    args = parser.parse_args()
    source = args.source
    info = json.loads((source / "summary.json").read_text())
    if (info["first"], info["count"]) != (734000, 96):
        parser.error("expected the 96 original worlds")
    for path in (source / "worlds.jsonl", source / "practice.jsonl", Path(trial.__file__)):
        if sha256(path.read_bytes()).hexdigest() != info["sha256"][path.name]:
            parser.error(f"source differs from recorded digest: {path.name}")

    original = defaultdict(list)
    with (source / "practice.jsonl").open() as practice:
        for p in map(json.loads, practice):
            if p["arm"] in ARMS:
                original[p["world"], p["station"], p["arm"]].append(p)

    args.output.mkdir(parents=True, exist_ok=False)
    totals = {region: {a: Counter() for a in ARMS} for region in ("AB", "C")}
    with (source / "worlds.jsonl").open() as worlds, (args.output / "pairs.jsonl").open("x") as out:
        for index, world in enumerate(map(json.loads, worlds)):
            assert world["world"] == 734000 + index
            seed = 57120000 + index
            rng = Random(seed)
            direct = world["direct"]
            for station in "ABC":
                data = world["stations"][station]
                altered, readings = replace_first_three(data, direct, rng)
                for arm in ARMS:
                    key = dict(world=world["world"], station=station, arm=arm)
                    rows = original[world["world"], station, arm]
                    before = replay(key, data, direct, data["train"], rows)
                    after = replay(key, data, direct, altered)
                    if arm == "receipt":
                        assert before["route"] == after["route"]
                        assert before["suggestion"] == after["suggestion"]
                    diff = compare(before, after, direct, data["coach"])
                    totals["C" if station == "C" else "AB"][arm].update(diff)
                    trial.write(out, dict(**key, seed=seed, direct=direct, coach=data["coach"],
                                          readings=readings, before=before, after=after))
    for region, arms in totals.items():
        for arm, stats in arms.items():
            assert stats["pairs"] == (192 if region == "AB" else 96)
            assert stats["solo_before"] == info["totals"][arm][region]["solo"]
    report = json.dumps(totals, sort_keys=True, indent=2)
    (args.output / "summary.json").write_text(report + "\n")
    print(report)


if __name__ == "__main__":
    main()
