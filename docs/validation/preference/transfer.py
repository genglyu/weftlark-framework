"""Use only the frozen placement weights to select vertical lift profiles."""

import argparse
from collections import Counter
import csv
from hashlib import sha256
from io import StringIO
from itertools import combinations, product
import json
from pathlib import Path


BRANCHES = ("S", "V", "SS", "SV", "VS", "VV")
PRIMARY = ("V-S", "SV-SS", "VV-VS", "SV-VS")
OTHER = ("SS-S", "SV-S", "VS-V", "VV-V", "VS-SS", "VV-SV")
HEIGHTS = range(1, 33)
MARGINS = range(1, 9)
HALVES = (4, 6, 9, 12)


def load_weights(data):
    states = {}
    for row in csv.DictReader(StringIO(data.decode())):
        key = int(row["world"]), row["branch"], int(row["batch"])
        w = int(row["weight"])
        if key in states or w not in range(0, 65, 4):
            raise ValueError(f"duplicate or invalid weight at {key}")
        states[key] = w
    first = min(world for world, _, _ in states)
    worlds = range(first, first + 96)
    if first not in (814000, 48157021) or states.keys() != set(product(worlds, BRANCHES, range(17))):
        raise ValueError("expected all 96 worlds, six branches and batches 0..16")
    result = {}
    for world in worlds:
        final = {b: states[world, b, 16] for b in BRANCHES}
        for b in BRANCHES:
            expected = 32 if len(b) == 1 else final[b[0]]
            if states[world, b, 0] != expected:
                raise ValueError(f"incorrect starting weight at {world} {b}")
        result[world] = {"neutral": 32, **final}
    return result


def choose(w, height):
    # Eight equally likely margins. Work at eight times the expected score.
    def value(n):
        minimum = (4 * height + n * n - 1) // (n * n)
        return w * max(0, 9 - minimum) - 8 * (2 * n)

    return max(HALVES, key=value)  # shortest first, including ties


def outcomes(n, height):
    # Both halves must stick. Multiply forces by 4*n² for integer comparisons.
    required = [abs(40 * n * n + sign * 4 * height) for sign in (1, -1)]
    return "".join("1" if max(required) <= (40 + r) * n * n else "0" for r in MARGINS)


def lift(w):
    choices = []
    for h in HEIGHTS:
        n = choose(w, h)
        bits = outcomes(n, h)
        # Check the optimizer against the actual force tests on all four paths.
        best = max((w * outcomes(k, h).count("1") - 8 * 2 * k, -k) for k in HALVES)
        assert (w * bits.count("1") - 8 * 2 * n, -n) == best
        if h <= 4:
            assert n == 4 and bits == "11111111"
        choices.append((2 * n, bits))
    return choices


def totals(choices):
    ticks = 8 * sum(t for t, _ in choices)
    passed = sum(bits.count("1") for _, bits in choices)
    stats = Counter(choices=len(choices), outcomes=8 * len(choices), ticks=ticks,
                    passed=passed, score=32 * passed - ticks)
    for n in HALVES:
        stats[f"chose_{2 * n}"] = sum(t == 2 * n for t, _ in choices)
    return stats


def compare(a, b, same_weight):
    assert a[:4] == b[:4]
    if same_weight:
        assert a == b
    counts = Counter(worlds=1, same_weight=same_weight, different_weight_same_actions=not same_weight and a == b,
                     slower=0, faster=0, same=0, gained=0, lost=0, tick_delta=0,
                     score_up=0, score_down=0, score_same=0)
    for (t, bits), (old_t, old_bits) in zip(a[4:], b[4:]):
        counts["slower" if t > old_t else "faster" if t < old_t else "same"] += 1
        for x, y in zip(bits, old_bits):
            counts["tick_delta"] += t - old_t
            counts["gained"] += x > y
            counts["lost"] += x < y
            d = 32 * (int(x) - int(y)) - t + old_t
            counts["score_up" if d > 0 else "score_down" if d < 0 else "score_same"] += 1
    dt = counts["tick_delta"]
    counts.update(worlds_slower=dt > 0, worlds_equal=dt == 0, worlds_faster=dt < 0,
                  score_delta=32 * (counts["gained"] - counts["lost"]) - dt)
    return counts


def run(weights, output):
    groups = {b: Counter() for b in ("neutral", *BRANCHES)}
    comparisons = {pair: Counter() for pair in PRIMARY + OTHER}
    comparisons.update({f"{b}-neutral": Counter() for b in BRANCHES})
    checks = Counter()
    with output.open("x", newline="") as stream:
        rows = csv.writer(stream, lineterminator="\n")
        rows.writerow(("world", "branch", "weight", "height_cm", "ticks", "passes_r1_to_r8"))
        for world, w in weights.items():
            profiles = {b: lift(value) for b, value in w.items()}
            for b, choices in profiles.items():
                groups[b].update(totals(choices))
                for h, (ticks, bits) in zip(HEIGHTS, choices):
                    rows.writerow((world, b, w[b], h, ticks, bits))
                if b != "neutral":
                    assert lift(32) == profiles["neutral"]
                    checks.update(reset_choices=len(HEIGHTS), no_trade_choices=4)
            for a, b in combinations(profiles, 2):
                if w[a] == w[b]:
                    assert profiles[a] == profiles[b]
                    checks.update(equal_weight_pairs=1)
            delta = {}
            for pair, counts in comparisons.items():
                a, b = pair.split("-")
                diff = compare(profiles[a], profiles[b], w[a] == w[b])
                if b == "neutral":
                    assert diff["score_delta"] <= 0
                counts.update(diff)
                delta[pair] = diff["tick_delta"]
            checks.update(reversals=delta["V-S"] > 0 and delta["SV-VS"] > 0)
    for pair, counts in comparisons.items():
        a, b = pair.split("-")
        assert counts["score_delta"] == groups[a]["score"] - groups[b]["score"]
        assert counts["gained"] - counts["lost"] == groups[a]["passed"] - groups[b]["passed"]
        assert counts["slower"] + counts["faster"] + counts["same"] == 96 * 28
    directions = {p: comparisons[p]["tick_delta"] > 0 and
                  comparisons[p]["worlds_slower"] > comparisons[p]["worlds_faster"] for p in PRIMARY}
    return dict(first=min(weights), worlds=len(weights), groups=groups, checks=checks,
                tradeoffs=comparisons, directions=directions)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("states", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error("run without -O to keep consistency checks")
    data = args.states.read_bytes()
    weights = load_weights(data)
    args.output.mkdir(parents=True, exist_ok=False)
    source = Path(__file__)
    choices = args.output / "lifts.csv"
    result = run(weights, choices)
    result["sha256"] = {"states.csv": sha256(data).hexdigest()}
    for path in (source, source.with_name("TRANSFER-PLAN.md"), choices):
        result["sha256"][path.name] = sha256(path.read_bytes()).hexdigest()
    (args.output / "summary.json").write_text(json.dumps(result, sort_keys=True, indent=2) + "\n")
    print(result["first"], result["directions"], result["checks"])


if __name__ == "__main__":
    main()
