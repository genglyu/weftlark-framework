"""Independent Rust/Python replay with generated inventories and inline mutations."""

import subprocess
import sys
from collections import Counter
from copy import deepcopy
from pathlib import Path
from random import Random

from weftlark.capability import identity, reply
from weftlark.lock import canonical, parse


def fixture():
    return parse(Path("protocol/profiles/runtime/capability-v1-cases.json").read_bytes())["sample"]


def link(d):
    for k, proof in d["checks"].items():
        proof.update(
            scope=identity(d["scope"]), offer=identity(dict(id=k, offer=d["offers"][k]))
        )
    return d


def generated(seed=20261230, count=768):
    """Small graphs with reconvergence, contention, alternatives, cycles and slack."""
    rng = Random(seed)
    base = fixture()
    for _ in range(count):
        d = deepcopy(base)
        d["budget"] = rng.choice((3, 6, 8, 16, 32, 256))
        d["goal"]["within_ns"] = str(rng.randrange(9, 26))
        offers, checks = d["offers"], d["checks"]
        needs = offers["catch"]["requires"]
        for i in range(rng.randrange(1, 9)):
            src = rng.choice(tuple(base["offers"]))
            key = f"peer{i}"
            p = offers[key] = deepcopy(offers[src])
            check = checks[key] = deepcopy(checks[src])
            p["delay_ns"] = str(rng.randrange(6))
            p["period_ns"] = str(rng.randrange(8, 12))
            if rng.randrange(2):
                p["resources"] = [rng.choice(("bus", "other", "hand.left", "hand.right"))]
            if p["kind"] in {"adapter", "behavior", "memory"} and rng.randrange(2):
                p["requires"]["aux"] = deepcopy(rng.choice([d["goal"], *needs.values()]))
            if rng.randrange(4) == 0:
                check["status"] = rng.choice(("unknown", "fail"))
            check["until_ns"] = str(rng.randrange(106, 125))
        if rng.randrange(4) == 0:
            d["busy"] = [rng.choice(("hand.left", "bus"))]
        if rng.randrange(6) == 0:
            checks["jaw"]["available"]["x"][0] = "mm"
        if rng.randrange(6) == 0:
            del checks[rng.choice(tuple(checks))]
        link(d)
        if rng.randrange(7) == 0:
            offers[rng.choice(tuple(offers))]["entry"] = "changed"
        yield canonical(d)


def shapes():
    base = link(fixture())
    for path in (
        (),
        ("scope",),
        ("goal",),
        ("goal", "port"),
        ("offers", "bridge"),
        ("checks", "jaw"),
        ("offers", "beam", "port"),
        ("offers", "catch", "requires"),
    ):

        def at(snapshot, path=path):
            for k in path:
                snapshot = snapshot[k]
            return snapshot

        for key in at(base):
            for wrong in (None, False, -1, 1.0, [], {}, "x", "a" * 64, "☃"):
                d = deepcopy(base)
                at(d)[key] = wrong
                yield canonical(d)
    yield b'{"capability":"1","capability":"1"}'
    yield b'["snapshot"]'
    yield b"{}"


def large(style, n):
    """No JSON nesting proportional to the dependency depth."""
    d = fixture()
    d["budget"] = n + 1
    d["offers"], d["checks"] = {}, {}
    template = fixture()
    slots = {}
    nodes = n + 1 if style == "deep" else 2
    for i in range(nodes):
        key = f"item.{i}"
        entry = deepcopy(template["offers"]["catch"])
        entry["port"]["interface"] = key
        entry["delay_ns"] = "0"
        entry["requires"] = {}
        d["offers"][key] = entry
        d["checks"][key] = deepcopy(template["checks"]["catch"])
        if i == 0:
            d["goal"]["port"] = entry["port"]
        else:
            need = d["goal"] | {"port": entry["port"]}
            for j in range(1 if style == "deep" else n):
                slots[f"slot.{j}"] = need
        slots = entry["requires"]
    return canonical(link(d))


def compare(exe, batch, expect=None):
    output = subprocess.run(
        [exe], input=b"\n".join(batch) + b"\n", capture_output=True, check=True, timeout=90
    ).stdout.splitlines()
    counts = Counter()
    for i, (raw, row) in enumerate(zip(batch, output, strict=True)):
        got, reference = parse(row), reply(raw)
        if canonical(got) != canonical(reference):
            raise AssertionError((i, identity(parse(raw)), got["error"], reference["error"]))
        if expect is not None:
            assert got["error"] is None and len(got["plan"]["steps"]) == expect
        counts[got["error"] or "ok"] += 1
    return counts


def main(exe):
    counts = compare(exe, [*generated(), *shapes()])
    for style, size in (("wide", 4096), ("deep", 1200)):
        counts.update(compare(exe, [large(style, size)], size + 1))
    print("Capability 1 differential", sum(counts.values()), dict(sorted(counts.items())))


if __name__ == "__main__":
    main(sys.argv[1])
