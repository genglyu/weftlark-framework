"""Make one cross-fixture table from two archived input-shaping notebooks."""

import json
from pathlib import Path


def read(name):
    data = json.loads(Path("perception", name + ".json").read_bytes())
    k = data["knowledge"]
    tables = data["motion"]["tables"]
    scores = [
        max(max(e / 300, v / 4000) for e, v in item["predicted"]) for item in k["alternatives"]
    ]
    pick = scores.index(min(scores))
    (single,) = (
        i
        for i, item in enumerate(k["alternatives"])
        if item["filter_sources"] == [0] and item["smoothing"] == 1
    )
    return (
        tables[pick],
        tables[single],
        dict(
            source=data["proposal"],
            predicted_best=pick,
            single=single,
            limitations=k["limits"],
        ),
    )


def increments(table, axis):
    values = [0] + [pair[axis] for pair in table]
    return [b - a for a, b in zip(values[:-1], values[1:], strict=True)]


def combine(a, b):
    # Compose the increments with a short moving average to reduce abrupt changes.
    # Each source sums to 1000. The five-tick box divides the product sum by 5.
    values = [0] * 45
    for i, x in enumerate(a):
        for j, y in enumerate(b):
            for offset in range(5):
                values[i + j + offset] += x * y
    if any(values[17:]) or min(values) < 0:
        raise ValueError("cannot fit the shared motion without truncating it")
    return [round(sum(values[:i]) / 5000) for i in range(1, 21)]


def main():
    left, a, a_ref = read("light")
    right, b, b_ref = read("heavy")
    axes = [combine(increments(a, i), increments(b, i)) for i in (0, 1)]
    common = list(zip(*axes, strict=True))
    note = dict(
        sources=[a_ref, b_ref],
        hypothesis="Each half-period filter may suppress the corresponding resonant mode "
        "in a cascade. An intermediate frequency may survive both filters.",
        test="Compare all three on a fresh move. Reject any table with tail error over "
        "300 um or speed over 4000 um/s. New motion or damping can invalidate all three.",
    )
    Path("skills/candidate").write_text(json.dumps(dict(tables=[left, right, common])) + "\n")
    Path("knowledge/common.json").write_text(json.dumps(note, indent=2) + "\n")


if __name__ == "__main__":
    main()
