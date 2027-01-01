"""Frozen design, sample validation and independent pixel scoring."""
import hashlib
import json
import math
import os
from pathlib import Path

THREADS = ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "OMP_THREAD_LIMIT", "MKL_NUM_THREADS",
           "BLIS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS", "NUMEXPR_NUM_THREADS")
os.environ.update(dict.fromkeys(THREADS, "1"))
os.environ.update(PYTHONHASHSEED="0", PYTHONDONTWRITEBYTECODE="1")

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SEEDS = (104729, 130363, 155921, 181081, 206369)
MACHINES = range(4)
FRAMES = 128
TRAIN = (8,) * 6 + (1, 1, 2, 4, 8, 16)
STEP_NS, FRAME_NS, MAX_PACKET = 500_000_000, 5_000_000, 16_384
PLAN = dict(seeds=SEEDS, train=TRAIN, frames=FRAMES, tools=[[i, i + 4] for i in MACHINES],
            candidates=8, step_ns=STEP_NS, frame_ns=FRAME_NS, packet_bytes=MAX_PACKET,
            early_seen=[0, 1, 2, 4, 8], tolerance_pixels=4)


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def dump(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def sub_seed(key):
    return int(digest(key.encode("ascii"))[:8], 16)


def input_plan(purpose):
    require(purpose in ("train", "test"), purpose)
    for seed in SEEDS:
        for g in (range(1, 13) if purpose == "train" else (None,)):
            for machine in MACHINES:
                for tool in ((machine, machine + 4) if g is None else (machine + 4 * (g > 6),)):
                    key = f"{seed}-{purpose}-{g or 0}-{tool}"
                    yield dict(id=key, seed=seed, machine=machine, tool=tool, generation=g,
                               purpose=purpose, n=TRAIN[g - 1] if g else FRAMES, data_seed=sub_seed(key))


def step_id(seed, arm, generation, machine):
    return f"{seed}-{arm}-{generation}-{machine}"


def steps():
    for seed in SEEDS:
        for g, n in enumerate(TRAIN, 1):
            for arm in ("IS" if g <= 6 else "ISF"):
                for m in MACHINES:
                    tool = m + 4 * (g > 6)
                    prev_arm = "S" if arm == "F" and g == 7 else arm
                    prev = step_id(seed, prev_arm, g - 1, m) if g > 1 else None
                    mail = [step_id(seed, arm, g - 1, j) for j in MACHINES
                            if j != m and g > 1 and arm == "S"]
                    yield dict(id=step_id(seed, arm, g, m), seed=seed, arm=arm, machine=m,
                               generation=g, tool=tool, prev=prev, n=n, swapped=g == 7,
                               seen=sum(TRAIN[6 if g > 6 else 0:g]),
                               input=f"{seed}-train-{g}-{tool}",
                               step_seed=sub_seed(f"{seed}-step-{g}-{m}")), mail


def tests():
    # Final repeats are fresh predictions with the chosen live state, no change signal.
    for phase, generations in (("old", range(1, 7)), ("new", range(6, 13)),
                               ("retest-old", (12,)), ("retest-new", (12,))):
        for g in generations:
            for seed in SEEDS:
                for arm in ("IS" if phase == "old" else "ISF"):
                    for m in MACHINES:
                        tool = m + 4 * phase.endswith("new")
                        source = "S" if arm == "F" and g == 6 else arm
                        yield dict(id=f"{seed}-{arm}-{phase}-{g}-{m}", seed=seed, arm=arm,
                                   machine=m, generation=g, tool=tool, phase=phase,
                                   seen=sum(TRAIN[6 if phase != "old" else 0:g]),
                                   input=f"{seed}-test-0-{tool}", step=step_id(seed, source, g, m))


def validate_input(batch, n):
    for key, shape, dtype in (("rgb", (n, 64, 64, 3), np.uint8), ("opening", (n,), np.float32),
                              ("label", (n, 2), np.int16), ("self", (n, 64, 64), bool),
                              ("target", (n, 64, 64), bool)):
        a = batch[key]
        require(a.shape == shape and a.dtype == dtype, f"wrong {key} shape or dtype")
    o, lab = batch["opening"], batch["label"]
    require(((o >= 0) & (o <= 1)).all(), "invalid opening")
    visible = batch["target"].any(axis=(1, 2))
    require(not (batch["target"] & batch["self"]).any(), "overlapping visible masks")
    require((lab[~visible] == -1).all(), "missing target label")
    require(((lab[visible] >= 0) & (lab[visible] < 64)).all(), "bad target coordinates")
    x, y = lab[visible].T
    require(batch["target"][visible, y, x].all(), "wrong target centre")
    if "kind" in batch:
        require(np.isin(batch["kind"], [0, 1, 2]).all() and
                np.array_equal(visible, batch["kind"] == 0), "inconsistent simulator kind")


def validate_log(log):
    require(isinstance(log, dict), "log must be a dictionary")
    branches = log["candidates"]
    require(isinstance(branches, list) and len(branches) == PLAN["candidates"], "expected 8 candidates")
    for b in branches:
        require(isinstance(b["id"], str) and b["id"], "bad candidate id")
        require(isinstance(b["parents"], list) and all(isinstance(p, str) and p for p in b["parents"]),
                "bad parents")
        require(type(b["score"]) in (float, int) and math.isfinite(b["score"]), "bad score")
        require(len(b) > 3, "candidate parameters or provenance missing")
    ids = {c["id"] for c in branches}
    require(len(ids) == len(branches) and log["selected"] in ids, "ambiguous selection")
    dump(log)


def score(batch, pred):
    p = np.asarray(pred, dtype=np.float64)
    lab = batch["label"]
    n = len(lab)
    require(p.shape == lab.shape and np.isfinite(p).all(), "invalid prediction")
    visible, silent = lab[:, 0] != -1, (p == -1).all(axis=1)
    hit = ~silent & (np.square(p - lab).sum(axis=1) <= PLAN["tolerance_pixels"] ** 2)
    correct = np.where(visible, hit, silent)
    # Nearest pixel is only for diagnostics. The tolerance uses unrounded outputs.
    x, y = np.floor(p + 0.5).T
    inside = (x >= 0) & (x < 64) & (y >= 0) & (y < 64)
    self_point = np.zeros(n, bool)
    self_point[inside] = batch["self"][inside, y[inside].astype(int), x[inside].astype(int)]
    marks = dict(correct=correct, self_point=self_point, self_error=self_point & ~correct,
                 miss=visible & silent, mislocated=visible & ~silent & ~hit,
                 false_positive=~visible & ~silent, outside=~inside & ~silent)
    groups = dict(all=np.ones(n, bool), visible=visible, absent=~visible)
    if "kind" in batch:
        groups.update(empty=batch["kind"] == 1, hidden=batch["kind"] == 2)
    return groups, marks
