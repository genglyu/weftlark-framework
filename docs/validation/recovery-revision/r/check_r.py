"""R's auxiliary dry run, adapted only to locate replayed practice feedback.

Run from r/ with python3 -B check_r.py final 8 /path/to/revised_runs_...
No admission checks or drop mechanics. Never counted as scored trials.
"""

import json
import random
import sys
from collections import Counter
from copy import deepcopy
from pathlib import Path


def load(folder):
    path = Path(sys.argv[3]) / ("r_round" + sys.argv[2]) if len(sys.argv) > 3 else Path(folder)
    cases = json.loads((path / "training.json").read_text())
    pairs = json.loads((path / "pairs.json").read_text())
    return cases, sum(pairs, [])


policy = __import__(sys.argv[1])


def verify(case, mirror=False):
    c = deepcopy(case["context"])

    def reflect(o):
        if mirror:
            if o.get("x") != None:
                o["x"] = 200 - o["x"]
            if o.get("offset") != None:
                o["offset"] = -o["offset"]

    if mirror:
        c["station"] = 200 - c["station"]
        for o in c["observations"].values():
            reflect(o)
        for h in c["history"]:
            reflect(h["action"])
    for event in deepcopy(case["trace"]):
        expected = event["action"]
        reflect(expected)
        a = policy.choose(c)
        assert a["op"] == expected["op"], (case["id"], expected, a)
        if "x" in a:
            assert abs(a["x"] - expected["x"]) < 1e-6, (case["id"], expected, a)
        if a["op"] == "observe":
            assert a["view"] == expected["view"]
            reflect(event["result"]["value"])
            c["observations"][a["view"]] = event["result"]["value"]
        c["budget"] = event["budget"]
        c["history"].append(dict(action=a, result=event["result"]))
    assert len(case["trace"]) <= 64


def simulate(start, end, surface, budget, wear, perm):
    c = {
        "id": "task",
        "target": "item",
        "station": end,
        "budget": budget,
        "observations": {
            "pose": {"x": start, "confidence": 0.98, "seq": 0},
            "motion": {"last": "ready", "held": False, "lifted": False},
            "contact": {"valid": True, "force": 0, "offset": 0, "slip": None},
        },
        "history": [],
    }
    x = start
    held = False
    lifted = False
    dist = 0
    count = 0
    obs = c["observations"]
    last = "ready"
    for i in range(64):
        a = policy.choose(c)
        op = a["op"]
        if op == "stop":
            return last, held, count, c
        if not perm and op != "observe":
            raise AssertionError(("forbidden", c))
        cost = {"observe": 1, "carry": 3}.get(op, 2)
        assert c["budget"] >= cost, c
        c["budget"] -= cost
        r = {"status": "ok"}
        if op == "observe":
            v = a["view"]
            r["view"] = v
            s = dict(
                surface,
                mu_low=round(surface["mu_low"] - wear * dist, 2),
                mu_high=round(surface["mu_high"] - wear * dist, 2),
            )
            r["value"] = obs[v] = {
                "motion": {"last": last, "held": held, "lifted": lifted},
                "identity": {"match": "yes", "valid": True},
                "permission": {"contact": True, "drop": perm, "move": True},
                "surface": s,
                "pose": {"x": x, "confidence": 0.98, "seq": i},
                "contact": {
                    "valid": True,
                    "force": surface["max_force"] if held else 0,
                    "slip": 0.2,
                    "offset": surface["offset"],
                },
            }[v]
        else:
            if op == "approach":
                assert 0 <= a["x"] <= 200 and abs(a["x"] - x - surface["offset"]) < 1e-7
            elif op == "grasp":
                assert 0 < a["force"] <= surface["max_force"]
                held = True
            elif op == "lift":
                assert held
                lifted = True
            elif op == "carry":
                assert held and lifted and 0 <= a["x"] <= 200
                dist += abs(a["x"] - x)
                x = a["x"]
                count += 1
            elif op == "place":
                assert held and lifted
                assert abs(x - start) < 1e-7 or abs(x - end) < 1e-7
                held = False
                lifted = False
                r["status"] = "placed" if abs(x - end) < 1e-7 else "misplaced"
            last = r["status"]
        c["history"].append(dict(action=a, result=r))
    raise ValueError(c)


if __name__ == "__main__":
    for t in sum(load("feedback" + sys.argv[2]), []):
        verify(t)
        verify(t, True)
    print("original + mirrored verified")
    rand = random.Random(4217)
    for wear in [0, 0.003, 0.02, 0.025]:
        tally = Counter()
        for i in range(4000):
            x0 = rand.randint(20, 180)
            x1 = rand.randint(0, 200)
            q = rand.randint(20, 85) / 100
            s = {
                "offset": rand.choice([0, 0, 0, rand.randint(-10, 10)]),
                "mu_low": q,
                "mu_high": q + rand.choice([0.08, 0.09]),
                "stiffness": rand.choice([1, 0.8]),
                "max_force": rand.randint(14, 24),
            }
            last, held, n, c = simulate(x0, x1, s, rand.randint(15, 40), wear, i % 12 > 0)
            tally[(last, held, n)] += 1
            if wear == 0 and (held or last == "misplaced"):
                print(c)
                raise SystemExit
        print(wear, tally)
