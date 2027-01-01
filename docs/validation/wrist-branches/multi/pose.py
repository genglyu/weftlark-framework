"""Read-only paired removal of all pose models on the frozen replacement frames."""
import argparse
from collections import Counter
import hashlib
import io
import json
import os
from pathlib import Path

for name in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "OMP_THREAD_LIMIT", "MKL_NUM_THREADS",
             "BLIS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[name] = "1"

import numpy as np

POLICY = "a79a19a4496f6331e1e527f12476893d396d8d66a57e26d86068c0e3c7e9f31e"
CHECKPOINTS = {6: 0, 7: 1, 8: 2, 9: 4, 10: 8, 12: 32}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def verified(path, digest):
    raw = path.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == digest, path)
    return raw


def records(root, manifest, name, count):
    raw = verified(root / name, manifest["records"][name])
    rows = [json.loads(line) for line in raw.splitlines()]
    by_id = {row["id"]: row for row in rows}
    require(len(by_id) == len(rows) == count, name)
    return by_id


def selected(step):
    log = step["log"]
    choice, = [c for c in log["candidates"] if c["id"] == log["selected"]]
    return choice["program"]


def predict(policy, program, frames):
    # Same operations and result dtype as predict(), sharing only _observe().
    return np.asarray([policy["_locate"](f[0], policy["_logits"](program, f))
                       for f in frames], dtype=np.int16)


def score(pred, target, own):
    silent = (pred == -1).all(axis=1)
    visible = target[:, 0] >= 0
    hit = (~silent) & (((pred.astype(np.int32) - target)**2).sum(axis=1) <= 16)
    correct = np.where(visible, hit, silent)
    x, y = pred.T
    inside = (x >= 0) & (x < 64) & (y >= 0) & (y < 64)
    count = np.count_nonzero(~correct[inside] & own[inside, y[inside], x[inside]])
    return correct, int(count)


def run(root):
    manifest = json.loads((root / "manifest.json").read_bytes())
    require(manifest["source"]["author/policy.py"] == POLICY, "different policy")
    require(manifest["plan"]["tolerance_pixels"] == 4, "different tolerance")
    seeds = manifest["plan"]["seeds"]
    require(len(set(seeds)) == len(seeds) == 5, "expected five seeds")
    inputs = records(root, manifest, "inputs.jsonl", 280)
    steps = records(root, manifest, "steps.jsonl", 600)
    tests = records(root, manifest, "tests.jsonl", 780)

    # Execute only the locally reviewed, pinned author file. Archived files
    # supply hashes, arrays and JSON parameter values, never executable code.
    local = Path(__file__).resolve().parents[1] / "author" / "policy.py"
    policy = {"__name__": "policy"}
    exec(compile(verified(local, POLICY), str(local), "exec"), policy)
    out = {a: {seen: Counter() for seen in CHECKPOINTS.values()} for a in "IS"}
    for seed in seeds:
        for machine in range(4):
            tool = machine + 4
            row = inputs[f"{seed}-test-0-{tool}"]
            require(row["purpose"] == "test" and row["tool"] == tool and row["n"] == 128,
                    row["id"])
            sha = row["sha256"]
            require(len(sha) == 64 and set(sha) <= set("0123456789abcdef"), "bad input digest")
            raw = verified(root / "artifacts" / (sha + ".npz"), sha)
            with np.load(io.BytesIO(raw), allow_pickle=False) as batch:
                frames = [policy["_observe"](im, op) for im, op in
                          zip(batch["rgb"], batch["opening"], strict=True)]
                target, own = batch["label"], batch["self"]
            require(len(frames) == len(target) == len(own) == 128, "wrong frame count")
            for arm in "IS":
                old = None
                for generation, seen in CHECKPOINTS.items():
                    step = steps[f"{seed}-{arm}-{generation}-{machine}"]
                    test = tests[f"{seed}-{arm}-new-{generation}-{machine}"]
                    require(test["input"] == row["id"] and test["input_sha256"] == sha
                            and test["seen"] == seen and test["step"] == step["id"]
                            and test["state"] == step["state"], test["id"])
                    program = selected(step)
                    poses = program["poses"]
                    # One model at most per stage, in order. Two models prove
                    # the second is new even if the old tool also has four pads.
                    # A retained pre-swap choice can use fewer than 48 old frames.
                    if generation == 6:
                        require(len(poses) == 1, "unexpected original pose count")
                    else:
                        require(len(poses) in (0, 2), "ambiguous pose after swap")
                    new = len(poses) == 2
                    if new:
                        if old is None:
                            old = poses[0]
                        require(poses[0] == old and len(poses[1]["center"]) == 4, "new model")
                    moves = new and bool(np.any(np.abs(poses[1]["slope"]) > 1e-9))

                    original = predict(policy, program, frames)
                    require(np.array_equal(original, test["pred"]), "different " + test["id"])
                    no_pose = predict(policy, dict(program, poses=[]), frames)
                    a, a_self = score(original, target, own)
                    b, b_self = score(no_pose, target, own)
                    out[arm][seen].update(
                        machines=1, frames=len(a), new_pose=int(new), new_nonzero_slope=int(moves),
                        original_correct=int(a.sum()), original_self_error=a_self,
                        without_correct=int(b.sum()), without_self_error=b_self,
                        gained_with_pose=int((a & ~b).sum()), lost_with_pose=int((~a & b).sum()),
                        both_correct=int((a & b).sum()), both_wrong=int((~a & ~b).sum()),
                    )
    return dict(policy_sha256=POLICY, records=manifest["records"], arms=out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("result", type=Path)
    print(json.dumps(run(parser.parse_args().result), indent=2))
