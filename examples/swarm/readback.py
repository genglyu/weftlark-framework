"""Independent readback of the saved schedules. Never imports a scheduler or a robot runtime."""

import csv
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path


def check_trial(record):
    """Rebuild the eligible sets by circular distance, with no flooding implementation."""
    n = record["size"]
    radius = record["radius"]
    offline = set(record["disabled"])
    pending = {i: (0, 0, 0 if radius == "demand" else radius) for i in range(n)}
    expected = []
    held_bays = set()
    busy = set()
    for tick in range(12):
        acceptable = defaultdict(list)
        for site, (_job, ready, limit) in pending.items():
            for arm in {(site + step) % n for step in range(-limit, limit + 1)}:
                if arm in offline or arm in busy:
                    continue
                if record["scene"] == "partition" and site // 2 != arm // 2:
                    continue
                hops = min(abs(site - arm), n - abs(site - arm))
                acceptable[arm].append((ready, hops, site, arm))
        # Equivalently take each robot's best edge, then the best edge per
        # station pair. Min over the union equals min over station minima.
        choices = [min(candidates) for candidates in acceptable.values()]
        if radius == "demand":
            visible = {s for _, _, s, _ in choices}
            for s in pending.keys() - visible:
                job, ready, limit = pending[s]
                pending[s] = (job, ready, min(2, limit + 1))
        winners = {}
        for edge in sorted(choices):
            winners.setdefault(edge[2] // 2, edge)
        for bay, (_, hops, station, arm) in sorted(winners.items()):
            if bay in held_bays:
                continue
            job, ready, limit = pending.pop(station)
            stuck = record["lost"] == station and job == 0
            expected.append((tick, station, job, arm, hops, tick - ready, stuck))
            if stuck:
                busy.add(arm)
                held_bays.add(bay)
            elif job < 2:
                pending[station] = (job + 1, tick + 1, 0 if radius == "demand" else radius)
    saved = [
        (
            e["slot"],
            e["site"],
            e["job"],
            e["inspector"],
            len(e["path"]) - 1,
            e["wait"],
            e["held"],
        )
        for e in record["events"]
    ]
    if expected != saved:
        raise ValueError(f"inconsistent allocation {record['run']}")
    return len(saved)


def read(path):
    with path.open() as f:
        return list(csv.DictReader(f))


def replay(root):
    runs = Counter()
    for base in (root, root / "demand", root / "paired"):
        groups = defaultdict(Counter)
        trials = read(base / "trials.csv")
        if len(trials) != len({x["run"] for x in trials}):
            raise ValueError("reused run")
        for row in trials:
            raw = (base / "events" / (row["run"] + ".json")).read_bytes()
            if hashlib.sha256(raw).hexdigest() != row["trace"]:
                raise ValueError("trace changed")
            r = json.loads(raw)
            keys = ("cells", "scene", "seed", "radius", "run")
            if [row[k] for k in keys] != [
                str(r[k]) for k in ("size", "scene", "seed", "radius", "run")
            ]:
                raise ValueError("identity mismatch")
            count = check_trial(r)
            if count != int(row["completed"]) + int(row["held"]):
                raise ValueError("wrong count")
            key = row["cells"], row["scene"], row["radius"]
            groups[key].update(
                {
                    k: int(v)
                    for k, v in row.items()
                    if k not in (*keys, "trace", "units", "last_slot", "max_wait")
                }
            )
            groups[key]["runs"] += 1
            runs.update(trials=1, started=count)
        for row in read(base / "summary.csv"):
            observed = groups.pop((row["cells"], row["scene"], row["radius"]))
            if any(int(row[k]) != v for k, v in observed.items()):
                raise ValueError("wrong totals")
        if groups:
            raise ValueError("missing group")
    for row in read(root / "feedback.csv"):
        filename = ".".join(row[k] for k in ("cells", "seed", "delay")) + ".json"
        events = json.loads((root / "feedback" / filename).read_bytes())
        bad = int(row["lost"]) // 2
        passed = sum(e["result"] == "pass" and e["gate"] != bad for e in events)
        if sum(e["held"] for e in events) != 1 or passed != int(row["finished_outside"]):
            raise ValueError("wrong feedback results")
        runs.update(feedback=1)
    for line in (root / "native.jsonl").read_bytes().splitlines():
        lane = json.loads(line)
        writes = []
        for req, ans in lane["timeline"]:
            if req["run"] != ans["run"] or req["event"]["resource"] != lane["lane"]:
                raise ValueError("wrong lane")
            if ans["result"]["write"]:
                writes.append(ans["result"]["write"]["values"])
            runs.update(messages=1)
        if (
            writes != [lane["command"]]
            or lane["timeline"][-1][1]["result"]["outcome"] != lane["verdict"]
        ):
            raise ValueError("wrong write")
        runs.update(lanes=1)
    required = dict(trials=1280, feedback=84, lanes=45, messages=449)
    if any(runs[k] != v for k, v in required.items()):
        raise ValueError(f"unexpected totals {runs}")
    return dict(runs)


if __name__ == "__main__":
    print(json.dumps(replay(Path(sys.argv[1])), sort_keys=True))
