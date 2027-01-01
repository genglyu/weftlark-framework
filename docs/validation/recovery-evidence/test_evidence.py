"""Independent exact-rational oracle for the synthetic evidence example."""

import json
import math
import random
import subprocess
import sys
from fractions import Fraction as F
from itertools import combinations

METHOD = "3cdf7dde7bb2760e84f199dc1927d023b6288b93f38a5456969bd921cf9be718"


def forecast(current, prior, remaining, floor=10000, rate=30000):
    lo, hi = current
    lo = max(lo, floor)
    if lo > hi:
        return None
    if prior is None:
        return max(floor, lo - rate * remaining), hi
    (oldlo, oldhi), distance = prior
    # Half-planes in (initial quantity, rate). Enumerate vertices of the
    # bounded feasible polygon, including degenerate line segments.
    planes = [(1, 0, oldhi), (-1, 0, -max(floor, oldlo)), (0, 1, rate), (0, -1, 0), (1, -distance, hi)]
    if lo > floor:
        planes.append((-1, distance, -lo))
    vertices = []
    for (a, b, c), (d, e, f) in combinations(planes, 2):
        det = a * e - b * d
        if not det:
            continue
        y, k = F(c * e - b * f, det), F(a * f - c * d, det)
        if all(x * y + z * k <= v for x, z, v in planes):
            vertices.append(max(F(floor), y - k * (distance + remaining)))
    return (math.floor(min(vertices)), math.ceil(max(vertices))) if vertices else None


def expected(r):
    if not isinstance(r, dict) or set(r) != {
        "method",
        "model",
        "x",
        "offset",
        "limit",
        "stiffness",
        "mu",
        "station",
        "prior",
    }:
        return None

    def integer(v, lo, hi):
        return type(v) is int and lo <= v <= hi

    def band(v):
        return type(v) is list and len(v) == 2 and all(integer(x, 0, 1000000) for x in v) and v[0] <= v[1]

    if (
        r["method"] != METHOD
        or type(r["model"]) is not bool
        or not integer(r["x"], 0, 200)
        or not integer(r["offset"], -200, 200)
        or not 0 <= r["x"] + r["offset"] <= 200
        or not integer(r["station"], 180, 180)
        or not integer(r["limit"], 1, 100)
        or not integer(r["stiffness"], 1, 1000)
        or not band(r["mu"])
    ):
        return None
    p = r["prior"]
    if p is not None and (
        type(p) is not dict or set(p) != {"x", "mu"} or not integer(p["x"], 0, 200) or not band(p["mu"])
    ):
        return None
    mu = r["mu"][0]
    speed = 5 if mu < 300000 else 10
    fraction = 1000 if mu < 300000 else 950 if r["stiffness"] < 900 else 850
    force = r["limit"] * fraction
    required = math.ceil(F((4501 + 25 * speed) * 10**9, force * r["stiffness"]))
    route = {"x": r["x"] + r["offset"], "station": r["station"], "force_mn": force, "speed": speed}
    out = {
        "grade": "unknown",
        "reason": "model",
        "lower_ppm": None,
        "upper_ppm": None,
        "required_ppm": required,
        "route": route,
    }
    if not r["model"]:
        return out
    prior = None if p is None else (p["mu"], abs(r["x"] - p["x"]))
    result = forecast(r["mu"], prior, abs(r["station"] - r["x"]))
    if result is None:
        out["reason"] = "conflict"
        return out
    lo, hi = result
    out.update(lower_ppm=lo, upper_ppm=hi)
    if lo >= required:
        out.update(grade="pass", reason="covered")
    elif hi < required:
        out.update(grade="fail", reason="insufficient")
    else:
        out.update(reason="overlap")
    return out


def main(binary):
    base = {
        "method": METHOD,
        "model": True,
        "x": 100,
        "offset": 0,
        "limit": 18,
        "stiffness": 1000,
        "mu": [700000, 710000],
        "station": 180,
        "prior": None,
    }
    cases = []

    def add(name, **changes):
        cases.append((name, {**base, **changes}))

    add("covered")
    add("no model", model=False)
    add("conflict", prior={"x": 99, "mu": [600000, 600000]})
    add("saturated", mu=[10000, 10000], prior={"x": 90, "mu": [90000, 90000]})
    add("same position", prior={"x": 100, "mu": [705000, 720000]})
    add("overlap", mu=[280000, 500000])
    add("insufficient", limit=1, stiffness=1)
    add("floating station", station=180.0)
    add("boolean station", station=True)
    add("bad method", method="0" * 64)
    add("bad interval", mu=[2, 1])
    add("bad position", x=200, offset=1)
    rng = random.Random(5321)
    for i in range(150):
        x = rng.randint(0, 200)
        px = rng.randint(0, 200)
        y = rng.randint(10000, 1000000)
        k = rng.randint(0, 30000)
        old = max(10000, y - k * abs(x - px))
        add(
            str(i),
            x=x,
            mu=[max(0, old - rng.randint(0, 50000)), min(1000000, old + rng.randint(0, 50000))],
            prior={"x": px, "mu": [y, y]},
            limit=rng.randint(1, 100),
            stiffness=rng.randint(1, 1000),
        )
    proc = subprocess.run(
        [binary],
        input="".join(json.dumps(r) + "\n" for _, r in cases),
        text=True,
        capture_output=True,
        check=True,
    )
    lines = proc.stdout.splitlines()
    if len(lines) != len(cases):
        raise AssertionError("wrong number of replies")
    for (name, row), line in zip(cases, lines):
        got, want = json.loads(line), expected(row)
        if got != want:
            raise AssertionError(f"{name}: {got!r} != {want!r}")
    print(f"recover_evidence: {len(cases)} independent cases agree")


if __name__ == "__main__":
    main(sys.argv[1])
