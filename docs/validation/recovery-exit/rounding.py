"""Post-hoc check of S's wear estimate. The frozen scores remain unchanged."""

import argparse
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from score_exit import HERE, SEEDS, check, classify, delta, evaluate, lab, line, read, total

SOURCE = HERE / "s/final.py"
OLD = 'base["mu_high"]+base["mu_low"]-s["mu_high"]-s["mu_low"]'
NEW = '(base["mu_high"]-s["mu_high"])+(base["mu_low"]-s["mu_low"])'
FIELDS = (
    "n",
    "delivered",
    "kept_done",
    "new_delivery",
    "confirmed",
    "all_five",
    "held",
    "held_refer",
    "misplaced",
    "placed_at_origin",
    "dropped",
    "slipped",
    "violation",
    "errors",
    "blocked_first",
    "blocked_later",
)


def verify(root):
    # On reproduction, reject different reference files before creating the copy.
    if (HERE / "rounding.json").is_file():
        previous = read(HERE / "rounding.json")
        for name in ("pins", "results"):
            check(lab.sha(HERE / (name + ".json")), previous[name], name)
    pins = read(HERE / "pins.json")
    for path, digest in pins["materials"].items():
        check(lab.sha(HERE / path), digest, path)
    owner = pins["authors"]["s"]
    chosen = owner["chosen"]
    for path in (SOURCE, HERE / "s" / (chosen + ".py")):
        check(lab.sha(path), owner["rounds"][chosen]["sha"], path.name)
    report = read(HERE / "results.json")
    version = report["versions"]["s"]
    for name in ("cases", "challenges"):
        check(lab.sha(root / (name + ".json")), report[name], name)
    check(lab.sha(root / "s.jsonl"), version["runs"], "ordinary traces")
    check(lab.sha(root / "s-challenges.jsonl"), version["challenges"]["runs"], "matched traces")
    return version


def starts(root, name):
    inputs = read(root / (name + ".json"))
    if name == "challenges":
        for row in inputs:
            tag = {k: row[k] for k in ("suite", "seed", "id")}
            yield tag, row["case"], [tag["suite"]]
        return
    for seed, batch in inputs.items():
        for key, case in batch.items():
            groups = ["original" if int(seed) in SEEDS else "fresh"]
            if case["cohort"] == "regressed_71":
                groups.append(seed)
            tag = dict(seed=int(seed), id=key, cohort=case["cohort"], use_old=False)
            yield tag, case, groups


def difference(tag, frozen, reordered, before, after):
    """Reconstruct both estimates at the first different action on a shared prefix."""
    a, b = (r["live"]["result"]["steps"] for r in (frozen, reordered))
    i = next(
        i for i, (x, y) in enumerate(zip(a, b, strict=False)) if x["action"] != y["action"]
    )
    check(a[:i], b[:i], "same evidence until the decision")
    check(a[i]["before"], b[i]["before"], "same physical state")
    reads = [s["result"]["value"] for s in a[:i] if s["result"].get("view") == "surface"]
    base, cur = reads[0], reads[-1]
    origin = a[0]["before"]["x"]
    d = abs(a[i]["before"]["x"] - origin)
    hi, lo = base["mu_high"], base["mu_low"]
    next_hi, next_lo = cur["mu_high"], cur["mu_low"]

    def outcome(steps, counts):
        return dict(
            carry_mm=[s["action"]["x"] for s in steps if s["action"]["op"] == "carry"],
            **{k: counts[k] for k in ("confirmed", "held", "misplaced", "dropped")},
        )

    return dict(
        **tag,
        origin_mm=origin,
        decision=i,
        intervals=[[lo, hi], [next_lo, next_hi]],
        frozen_wear=max(0, (hi + lo - next_hi - next_lo) / (2 * d)),
        reordered_wear=max(0, ((hi - next_hi) + (lo - next_lo)) / (2 * d)),
        frozen=outcome(a, before),
        reordered=outcome(b, after),
    )


def summarize(before, after, expected):
    baseline = total(before.values())
    check(baseline, {k: expected[k] for k in baseline}, "archived S totals")
    result = total(after.values())
    return dict(
        frozen={k: baseline[k] for k in FIELDS},
        reordered={k: result[k] for k in FIELDS},
        new_delivery=delta(after, before, "new_delivery"),
        confirmed=delta(after, before, "confirmed"),
    )


def replay(root):
    version = verify(root)
    bench, _ = lab.load()
    frozen = bench.checked_policy(SOURCE)
    source = SOURCE.read_text()
    check(source.count(OLD), 1, "one wear expression")
    out = Path(tempfile.mkdtemp(prefix="exit_rounding_", dir=lab.ROOT / "build"))
    print(out, flush=True)
    path = out / "reordered.py"
    path.write_text(source.replace(OLD, NEW))
    reordered = bench.checked_policy(path)
    groups, changes, hashes = {}, [], {}
    for name, filename, count in (
        ("cases", "s.jsonl", 960),
        ("challenges", "s-challenges.jsonl", 348),
    ):
        old_file, new_file = out / filename, out / ("reordered-" + filename)
        with old_file.open("x") as left, new_file.open("x") as right:
            n = 0
            for tag, case, labels in starts(root, name):
                a, b = (evaluate(bench, case, fn) for fn in (frozen, reordered))
                line(left, dict(**tag, **a))
                line(right, dict(**tag, **b))
                before, after = classify(case, a), classify(case, b)
                key = f"{tag['seed']}/{tag['id']}"
                for label in labels:
                    x, y = groups.setdefault(label, ({}, {}))
                    check(key in x, False, "duplicate pair")
                    x[key], y[key] = before, after
                if a != b:
                    changes.append(difference(tag, a, b, before, after))
                n += 1
        check(n, count, name)
        check(lab.sha(old_file), lab.sha(root / filename), "complete frozen replay")
        hashes[name] = dict(n=n, frozen=lab.sha(old_file), reordered=lab.sha(new_file))
    expected = {key: version[key] for key in ("original", "fresh")}
    for seed, batch in version["seeds"].items():
        if "regressed_71" in batch:
            expected[seed] = batch["regressed_71"]
    for key in ("slow", "fast", "stable", "changed"):
        expected[key] = version["challenges"][key]
    check(groups.keys(), expected.keys(), "paired groups")
    return dict(
        pins=lab.sha(HERE / "pins.json"),
        results=lab.sha(HERE / "results.json"),
        frozen=lab.sha(SOURCE),
        reordered=lab.sha(path),
        traces=hashes,
        groups={k: summarize(*groups[k], v) for k, v in expected.items()},
        changed=changes,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--export", type=Path)
    args = parser.parse_args()
    result = replay(args.directory)
    if args.export:
        lab.write(args.export, result)
    else:
        check(result, read(HERE / "rounding.json"), "post-hoc arithmetic comparison")
        print("Frozen S and reordered wear estimates verified.")
