"""Private paired practice generator and frozen-policy feedback."""

import argparse
import contextlib
import copy
import io
import json
import random
import shutil
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
DISC = ROOT / "docs/validation/recovery-discovery"
sys.path.insert(0, str(DISC))
import lab

SEED = 20271109
NORTH_SHA = "da329f2832f00ad124d610263140924d3fd72a10477b076771fa5de60e5dc8d6"
TRAIN_SHA = "697f1f3f0d605ac534eb258370fb4895b2fbcf944837361cca430beaa53749f8"
PAIRS_SHA = "b56b501b1fe3ae9a15e8d39d62f52e04ed86a1eeeaf6ff0b001ff269f6ca1da6"
HOLDOUT_SEEDS = (20271117, 20271124)


def encoded(v):
    return json.dumps(v, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def public_run(bench, case, policy, ident):
    pub, raw = lab.execute(bench, case, policy)
    return dict(id=ident, **pub), raw


def generate_pairs(bench, study, seed, count=32):
    policy_path = DISC / "north/first.py"
    if lab.sha(policy_path) != NORTH_SHA:
        raise ValueError("north first digest")
    policy = bench.checked_policy(policy_path)
    rng = random.Random(seed)
    candidates = []
    for c in bench.blind_inputs(seed):
        w = c["world"]
        prior = w["prior"]
        if not prior or prior[-1]["result"]["status"] not in (
            "miss",
            "weak",
            "slipped",
            "dropped",
        ):
            continue
        if any(s["action"]["op"] == "carry" for s in prior):
            continue
        cap = study.capture(bench, c, True)
        case = dict(world=cap["world"], context=cap["context"])
        case["context"]["id"] = "task"
        pub, raw = public_run(bench, case, policy, "unused")
        if not pub["score"]["delivered"]:
            continue
        candidates.append((case, pub, raw, c["id"]))
    rng.shuffle(candidates)
    pairs = []
    private = []
    used = set()
    for case, pub, raw, cid in candidates:
        if cid in used:
            continue
        # Select a rate within the declared interval, independent of visible inputs.
        rate = rng.uniform(0.008, 0.027)
        left = copy.deepcopy(case)
        right = copy.deepcopy(case)
        left["world"]["decay"] = 0
        right["world"]["decay"] = rate
        pa, ra = public_run(bench, left, policy, "unused")
        pb, rb = public_run(bench, right, policy, "unused")
        if not pa["score"]["delivered"] or not any(s["result"]["status"] == "dropped" for s in pb["trace"]):
            continue
        if encoded(pa["context"]) != encoded(pb["context"]):
            raise ValueError("context differs")
        divergence = None
        for i, (a, b) in enumerate(zip(pa["trace"], pb["trace"])):
            if a != b:
                if a["action"] != b["action"] or a["budget"] != b["budget"]:
                    raise ValueError("divergent action or budget")
                if a["result"] == b["result"]:
                    raise ValueError("non-result divergence")
                if a["action"]["op"] != "carry" or b["result"]["status"] != "dropped":
                    raise ValueError("unexpected first divergence")
                divergence = i
                break
        if divergence is None:
            continue
        used.add(cid)
        sides = [(left, pa), (right, pb)]
        if rng.getrandbits(1):
            sides.reverse()
        pairs.append([p for _, p in sides])
        private.append(dict(source_id=cid, rate=rate, divergence=divergence, cases=[x for x, _ in sides]))
        if len(pairs) == count:
            break
    if len(pairs) != count:
        raise ValueError("insufficient valid pairs")
    # Neutral IDs are independent of pair position and side.
    ids = [f"R{i:02}" for i in range(1, 2 * count + 1)]
    rng.shuffle(ids)
    for pair in pairs:
        for record in pair:
            record["id"] = ids.pop()
    return pairs, private


def training_records():
    log = io.StringIO()
    bench, study = lab.load()
    with contextlib.redirect_stdout(log):
        lab.generate(bench, study)
    training_path = Path(log.getvalue().strip())
    if lab.sha(training_path) != TRAIN_SHA:
        raise ValueError("training digest")
    training = json.loads(training_path.read_text())
    private = json.loads((training_path.parent / "private.json").read_text())["items"]
    return training, private, training_path


def generate(local=False):
    bench, study = lab.load()
    pairs, private = generate_pairs(bench, study, SEED, 16)
    training, train_private, training_path = training_records()
    build = ROOT / "build"
    build.mkdir(parents=True, exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="pair_lab_", dir=build))
    lab.write(out / "pairs.json", pairs)
    if lab.sha(out / "pairs.json") != PAIRS_SHA:
        raise ValueError("pairs digest")
    shutil.copyfile(training_path, out / "training.json")
    lab.write(
        out / "private.json",
        dict(
            seed=SEED,
            bench_sha256=lab.BENCH_SHA,
            north_sha256=NORTH_SHA,
            training_private=train_private,
            pairs=private,
            public_pairs=pairs,
            training=training,
        ),
    )
    if local:
        print(json.dumps(dict(private=str(out / "private.json"), directory=str(out))))
    else:
        tmp = Path(tempfile.mkdtemp(prefix="work_"))
        for side in ("a", "b", "c"):
            d = tmp / side
            d.mkdir()
            brief = "supplement.md" if side == "c" else "assignment.md"
            shutil.copyfile(HERE / brief, d / "assignment.md")
            shutil.copyfile(DISC / "api.md", d / "api.md")
            shutil.copyfile(out / "training.json", d / "training.json")
            shutil.copyfile(out / "pairs.json", d / "pairs.json")
        print(json.dumps(dict(work=str(tmp), private=str(out / "private.json"))))


def generate_holdouts():
    """Return private pair structures per seed without writing public exports."""
    bench, study = lab.load()
    return {seed: generate_pairs(bench, study, seed, 32)[1] for seed in HOLDOUT_SEEDS}


def write_holdouts():
    pairs = generate_holdouts()
    build = ROOT / "build"
    build.mkdir(parents=True, exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="pair_holdouts_", dir=build))
    for seed, items in pairs.items():
        lab.write(
            out / (str(seed) + ".json"),
            dict(seed=seed, bench_sha256=lab.BENCH_SHA, north_sha256=NORTH_SHA, pairs=items),
        )
    print(out)


def feedback(private_path, policy_path, digest, out):
    if lab.sha(policy_path) != digest:
        raise ValueError("policy digest")
    bench, _ = lab.load()
    policy = bench.checked_policy(policy_path)
    p = json.loads(private_path.read_text())
    if p["bench_sha256"] != lab.BENCH_SHA:
        raise ValueError("bench digest")
    out.mkdir(parents=True, exist_ok=False)
    training = []
    for e in p["training_private"]:
        pub, _ = public_run(bench, e["case"], policy, e["id"])
        training.append(pub)
    pairs = []
    for pair, records in zip(p["pairs"], p["public_pairs"]):
        result = []
        for case, record in zip(pair["cases"], records):
            pub, _ = public_run(bench, case, policy, record["id"])
            result.append(pub)
        pairs.append(result)
    lab.write(out / "training.json", training)
    lab.write(out / "pairs.json", pairs)
    print(out)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--generate", action="store_true")
    p.add_argument("--local", action="store_true")
    p.add_argument("--holdouts", action="store_true")
    p.add_argument("--private", type=Path)
    p.add_argument("--policy", type=Path)
    p.add_argument("--sha256")
    p.add_argument("--output", type=Path)
    a = p.parse_args()
    if a.holdouts:
        write_holdouts()
    elif a.generate:
        generate(a.local)
    elif all((a.private, a.policy, a.sha256, a.output)):
        feedback(a.private, a.policy, a.sha256, a.output)
    else:
        p.error("provide --generate or --private --policy --sha256 --output")


if __name__ == "__main__":
    main()
