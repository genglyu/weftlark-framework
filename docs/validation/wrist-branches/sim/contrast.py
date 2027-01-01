"""Post-hoc paired camera check. Run python3 -B sim/contrast.py results/main."""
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


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def verified(path, digest):
    raw = path.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == digest, f"wrong digest for {path}")
    return raw


def records(root, manifest, file, n):
    raw = verified(root / file, manifest["records"][file])
    rows = [json.loads(line) for line in raw.splitlines()]
    by_id = {row["id"]: row for row in rows}
    require(len(rows) == len(by_id) == n, f"incomplete or repeated rows in {file}")
    return by_id


def frames(root, item):
    file = root / "artifacts" / (item["sha256"] + ".npz")
    raw = verified(file, item["sha256"])
    require(len(raw) == item["bytes"], file)
    with np.load(io.BytesIO(raw), allow_pickle=False) as sample:
        rgb, opening, label = (sample[key] for key in ("rgb", "opening", "label"))
    require(rgb.shape == (128, 64, 64, 3) and rgb.dtype == np.uint8, file)
    require(opening.shape == (128,) and opening.dtype == np.float32, file)
    require(label.shape == (128, 2) and label.dtype == np.int16, file)
    # Widen before adding 128 so no bright pixel can wrap around.
    half = ((rgb.astype(np.uint16) + 128) // 2).astype(np.uint8)
    for a in (rgb, half, opening, label):
        a.flags.writeable = False
    return rgb, half, opening, label


def outcomes(label, pred):
    require(pred.shape == label.shape and np.isfinite(pred).all(), "invalid prediction")
    visible = label[:, 0] >= 0
    silent = (pred == -1).all(axis=1)
    near = ((pred.astype(np.float64) - label)**2).sum(axis=1) <= 16
    hit = visible & ~silent & near
    correct_empty = ~visible & silent
    return dict(hit=hit, mislocated=visible & ~silent & ~near, miss=visible & silent,
                correct_empty=correct_empty, false_positive=~visible & ~silent,
                correct=hit | correct_empty)


def compare(label, normal, half):
    a, b = outcomes(label, normal), outcomes(label, half)
    ac, bc = a["correct"], b["correct"]
    return {
        "normal": a, "half": b,
        "paired": dict(both_correct=ac & bc, lost=ac & ~bc, gained=~ac & bc,
                       both_wrong=~ac & ~bc, changed=(normal != half).any(axis=1),
                       hit_to_miss=a["hit"] & b["miss"], miss_to_hit=a["miss"] & b["hit"]),
    }


def summarize(totals):
    normal = totals["normal"]
    visible = normal["hit"] + normal["mislocated"] + normal["miss"]
    empty = normal["correct_empty"] + normal["false_positive"]
    pair = totals["paired"]
    for metrics in (normal, totals["half"]):
        require(sum(metrics[k] for k in ("hit", "mislocated", "miss")) == visible,
                "changed visible count")
        require(metrics["correct_empty"] + metrics["false_positive"] == empty,
                "changed absent count")
    require(pair["both_correct"] + pair["lost"] == normal["correct"], "normal mismatch")
    require(pair["both_correct"] + pair["gained"] == totals["half"]["correct"], "half mismatch")
    return dict(frames=visible + empty, visible=visible, empty_or_hidden=empty, **totals)


def run(root):
    manifest = json.loads((root / "manifest.json").read_bytes())
    require("ended" in manifest and "records" in manifest, "wait for the completed main run")
    plan = manifest["plan"]
    seeds = plan["seeds"]
    require(len(set(seeds)) == len(seeds) == 5 and plan["frames"] == 128
            and plan["tolerance_pixels"] == 4, "expected the frozen five-seed design")
    data = records(root, manifest, "inputs.jsonl", 280)
    steps = records(root, manifest, "steps.jsonl", 600)
    tests = records(root, manifest, "tests.jsonl", 780)
    code_path = Path(__file__).resolve().parent.parent / "author" / "policy.py"
    digest = manifest["source"]["author/policy.py"]
    code = verified(code_path, digest)
    namespace = {"__name__": "policy"}
    exec(compile(code, str(code_path), "exec"), namespace)
    predict = namespace["predict"]

    tools = (4, 5, 6, 7)
    totals = {arm: {key: {name: Counter() for name in ("normal", "half", "paired")}
                    for key in ("all", *tools)} for arm in "ISF"}
    for seed in seeds:
        for tool in tools:
            machine = tool - 4
            item = data[f"{seed}-test-0-{tool}"]
            require(item["purpose"] == "test" and item["seed"] == seed and item["tool"] == tool
                    and item["machine"] == machine and item["n"] == 128, item["id"])
            rgb, half, opening, label = frames(root, item)
            for arm in "ISF":
                step = steps[f"{seed}-{arm}-12-{machine}"]
                require(step["generation"] == 12 and step["arm"] == arm
                        and step["machine"] == machine and step["seed"] == seed
                        and step["tool"] == tool and step["seen"] == 32, step["id"])
                log = step["log"]
                selected, = [c["program"] for c in log["candidates"] if c["id"] == log["selected"]]
                before = json.dumps(selected, sort_keys=True)
                # Only the JSON program is needed. No serialized learner state is read.
                normal = predict({"program": selected}, rgb, opening)
                for phase in ("new", "retest-new"):
                    check = tests[f"{seed}-{arm}-{phase}-12-{machine}"]
                    require(check["step"] == step["id"] and check["state"] == step["state"]
                            and check["input"] == item["id"] and check["input_sha256"] == item["sha256"]
                            and check["phase"] == phase and check["generation"] == 12
                            and check["arm"] == arm and check["machine"] == machine
                            and check["seed"] == seed and check["tool"] == tool
                            and np.array_equal(normal, check["pred"]), check["id"])
                dimmed = predict({"program": selected}, half, opening)
                require(before == json.dumps(selected, sort_keys=True), "program mutated")
                paired = compare(label, normal, dimmed)
                for key in ("all", tool):
                    for name, masks in paired.items():
                        totals[arm][key][name].update({k: int(v.sum()) for k, v in masks.items()})
    arms = {arm: {key: summarize(value) for key, value in by_tool.items()}
            for arm, by_tool in totals.items()}
    return dict(transform="uint8(floor((uint16(rgb)+128)/2))", generation=12,
                original_predictions_equal_to=["new", "retest-new"], seeds=seeds,
                policy_sha256=digest, record_sha256=manifest["records"], arms=arms)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("main", type=Path)
    print(json.dumps(run(parser.parse_args().main), indent=2))
