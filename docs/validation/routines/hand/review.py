"""Recount archived hand decisions from observations and scored branches only."""

import csv
import hashlib
import io
import json
import math
import subprocess
import sys

import numpy as np

REV = "9d808cc64448de60643a0566b8588092bc297afd"


def blob(name):
    return subprocess.check_output(
        [
            "git",
            "--no-lazy-fetch",
            "-C",
            sys.argv[1],
            "cat-file",
            "blob",
            f"{REV}:reports/pen/thumb_{name}",
        ]
    )


def archived_rows(name, data):
    rows = csv.DictReader(blob(f"signal/{name}.csv").decode().splitlines())
    rows = [r for r in rows if r.get("method", "full") == "full"]
    keys = [(int(r["seed"]), int(r["sub"])) for r in rows]
    assert keys == list(zip(data["seed"], data["sub"], strict=True))
    return rows


def forecast(model, inputs):
    # Trees compare rounded binary32 measurements with binary64 cut points.
    def leaf(tree, row):
        i = 0
        while tree[i][0] >= 0:
            feature, cut, right = tree[i]
            i = i + 1 if row[feature] <= cut else right
        return tree[i][1:]

    assert inputs.shape[1] == model["width"] and np.isfinite(inputs).all()
    rows = inputs.astype(np.float32).tolist()
    trees = model["forest"]
    return sum(np.array([leaf(tree, r) for r in rows]) for tree in trees) / len(trees)


def replay(model, now, floor):
    # Compare independent integer expressions with all 44 original trees.
    x, m = (np.rint(z * 1000).astype(int) for z in (now, floor))
    assert np.array_equal(x / 1000, now) and np.array_equal(m / 1000, floor)
    assert (m >= 0).all() and (x <= 20000).all() and x.shape[1] == 11
    assert np.array_equal(m, np.minimum.accumulate(np.minimum(x, m[:, :1]), axis=1))
    original = np.empty_like(now, dtype=bool)
    for k, tree in enumerate(model["local"]):
        p = now[:, k]
        readings = np.column_stack(
            (now[:, 0], p, p - now[:, 0], p - now[:, max(k - 1, 0)], floor[:, k])
        )
        original[:, k] = forecast(tree, readings)[:, 0] > model["limits"]["local"][k]
    reduced = np.zeros_like(original)
    reduced[:, :5] = True
    a, b, c = x[:, 0], x[:, 5], x[:, 6]
    reduced[:, 5] = np.where(
        a - b >= 83, (a >= 268) & (b >= 172) & (m[:, 5] >= 171), m[:, 5] >= 174
    )
    reduced[:, 6] = (a >= 340) & np.where(
        a - c >= 99, m[:, 6] >= 185, (m[:, 6] >= 210) & ((a - c >= 92) | (b - c >= 16))
    )
    raw = reduced & (m > 20)
    assert np.array_equal(raw, original & (floor > 0.020))
    kept = np.logical_and.accumulate(raw, axis=1)
    print(f"ticks={kept.size} willing={kept.sum()} differences=0")
    return kept


def support(data, model):
    local = replay(model, data["now"], data["floor"])
    bad, stop, force, span, retained = np.moveaxis(data["observed"], -1, 0)
    assert np.array_equal(retained, (force > 0.005) & (span < 1))
    held = (bad < 0) & (stop == 20) & (retained == 1) & (data["history"][:, None] == 1)
    fixed = np.broadcast_to(data["lags"] <= model["until"], local.shape)
    rows = archived_rows("notice", data)
    assert np.array_equal(held, [[int(v) for v in r["support_mask"]] for r in rows])
    for name, answers in (("fixed", fixed), ("local", local)):
        assert np.array_equal(answers.sum(axis=1) - 1, [int(r[name]) for r in rows])
        for sub in (1, 2, 4):
            mask = data["sub"] == sub
            good = (answers & held)[mask].sum()
            errors = (answers & ~held)[mask].any(axis=1).sum()
            print(
                f"{1 / sub:g} ms n={mask.sum()} {name} kept={good}/{held[mask].sum()} over={errors}"
            )


def compare(trials, offer):
    # Choose using only the R-20 ms observation. Join outcomes after selection.
    scores = forecast(offer["full"], trials["preview"][:, 0])
    picked = scores.argmax(axis=1)
    estimates = scores.max(axis=1)
    ok = trials["grid"][:, :, 0, :, 0]
    assert np.isin(ok, (0, 1)).all()
    complete = (ok == 1).all(axis=2)
    pairs = complete[:, :-2] & complete[:, 2:]
    fixed = pairs[:, offer["fixed"]]
    chosen = pairs[np.arange(len(picked)), picked]
    rows = archived_rows("slots", trials)
    assert np.array_equal(pairs, [[int(v) for v in r["available_pairs"]] for r in rows])
    assert np.array_equal(5 * picked, [int(r["early_ms"]) for r in rows])
    assert np.array_equal(estimates, [float(r["score"]) for r in rows])
    assert np.array_equal(chosen, [int(r["both"]) for r in rows])
    for sub in (1, 2, 4):
        mask = trials["sub"] == sub
        a, b = fixed[mask], chosen[mask]
        wins, losses = int((~a & b).sum()), int((a & ~b).sum())
        n = wins + losses
        tail = sum(math.comb(n, i) for i in range(min(wins, losses) + 1))
        print(
            f"{1 / sub:g} ms fixed={a.sum()} chosen={b.sum()} gained={wins} lost={losses} "
            f"paired_p={min(1, 2 * tail / 2**n):.6f}"
        )
    mask = trials["sub"] == 2
    lo, hi = offer["cuts"]
    score, y = estimates[mask], chosen[mask]
    for g in (score < lo, (lo <= score) & (score <= hi), score > hi):
        print(
            f"band mean={score[g].mean():.2%} chosen={y[g].sum()}/{g.sum()} "
            f"fixed={fixed[mask][g].sum()}"
        )
    frequency = np.array(offer["probability"])[picked[mask]]
    print(
        f"brier={np.mean((score - y) ** 2):.6f} frequency={np.mean((frequency - y) ** 2):.6f}"
    )


def main():
    model = blob("defer/notice.json")
    offer = json.loads(blob("signal/offer.json"))
    old, new, cues = (
        blob(name) for name in ("defer/interrupt.npz", "signal/notice.npz", "signal/cues.npz")
    )
    with (
        np.load(io.BytesIO(old)) as earlier,
        np.load(io.BytesIO(new)) as data,
        np.load(io.BytesIO(cues)) as trials,
    ):
        assert hashlib.sha256(model).hexdigest() == str(data["model"])
        assert hashlib.sha256(cues).hexdigest() == str(data["source"])
        model = json.loads(model)
        assert hashlib.sha256(old).hexdigest() == model["evidence"]["interrupt.npz"]
        arrival = earlier["arrival"]
        assert arrival.shape == (1833, 11, 5)
        replay(model, arrival[..., 4], arrival[..., 0])
        assert all(np.array_equal(data[k], trials[k]) for k in ("seed", "sub", "history"))
        keys = set(zip(data["seed"], data["sub"], strict=True))
        assert len(keys) == len(data["seed"]) == 969 and all(
            6340000 <= k < 6344800 for k, _ in keys
        )
        assert np.array_equal(data["lags"], np.arange(11)) and model["until"] == 4
        assert trials["arms"][0] == "original" and trials["effects"][0] == "ok"
        assert trials["steps"].tolist() == [0, -1, 1]
        assert trials["clocks"].tolist() == [0, 5, 10, 15, 20]
        assert offer["description"]["slots"] == [[0, 10], [5, 15], [10, 20]]
        assert offer["description"]["previews_ms"][0] == -20 and offer["fixed"] == 1
        support(data, model)
        compare(trials, offer)


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 2:
        raise SystemExit("python3 -IB review.py /path/to/Astra-hand")
    main()
