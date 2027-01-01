"""Private offline discovery laboratory. Public exports contain only task inputs and feedback."""

import argparse
import copy
import hashlib
import json
import random
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
LAB = ROOT / "examples/recovery_lab"
EVIDENCE = ROOT / "docs/validation/recovery-evidence"
BENCH_SHA = "8f46b10d67dc8c42f655f6b08b5a4fc8d7c9cb31f5ef600aee168029b51b8abc"
V3_SHA = "3cdf7dde7bb2760e84f199dc1927d023b6288b93f38a5456969bd921cf9be718"
TRAIN_SEED = 20270816


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path, value):
    with path.open("x") as f:
        json.dump(value, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")


def load():
    if sha(LAB / "bench.py") != BENCH_SHA or sha(LAB / "policy_v3.py") != V3_SHA:
        raise ValueError("frozen inputs changed")
    sys.path.insert(0, str(LAB))
    import bench

    sys.path.insert(0, str(EVIDENCE))
    import study

    return bench, study


def starting_points(bench, study, seed):
    cases = bench.blind_inputs(seed)
    if len(cases) != 160:
        raise ValueError("population")
    result = []
    for case in cases:
        if case["world"]["prior"]:
            data = study.capture(bench, case, True)
            w, ctx = data["world"], data["context"]
        else:
            w, ctx = bench.initial_context(case)
        ctx = copy.deepcopy(ctx)
        ctx["id"] = "task"
        result.append(dict(id=case["id"], world=w, context=ctx))
    return result


def execute(bench, case, policy):
    w = copy.deepcopy(case["world"])
    ctx = copy.deepcopy(case["context"])
    r = bench.run_trial(w, ctx, lambda c: bench.call_policy(policy, c), "practice")
    public = dict(
        context=case["context"],
        trace=[
            dict(action=s["action"], result=s["result"], budget=s["after"]["budget"]) for s in r["steps"]
        ],
        score=dict(delivered=r["physical_success"], holding=r["final"]["held"]),
    )
    return public, r


def category(case, public):
    prior = case["world"].get("prior", [])
    # An actual carry failure, either in the first attempt or in the public V3 run.
    dropped = any(s["action"]["op"] == "carry" and s["result"]["status"] == "dropped" for s in prior)
    dropped |= any(
        s["action"]["op"] == "carry" and s["result"]["status"] == "dropped" for s in public["trace"]
    )
    if dropped:
        return "drop"
    if public["score"]["delivered"]:
        return "delivery"
    return "other"


def generate(bench, study):
    cases = starting_points(bench, study, TRAIN_SEED)
    policy = bench.checked_policy(LAB / "policy_v3.py")
    rng = random.Random(TRAIN_SEED)
    pools = {k: [] for k in ("drop", "delivery", "other")}
    for case in cases:
        public, _ = execute(bench, case, policy)
        pools[category(case, public)].append((case, public))
    chosen = []
    for key, n in [("drop", 12), ("delivery", 12), ("other", 8)]:
        rng.shuffle(pools[key])
        chosen.extend(pools[key][:n])
        del pools[key][:n]
    if len(chosen) < 32:
        remainder = [item for pool in pools.values() for item in pool]
        rng.shuffle(remainder)
        chosen.extend(remainder[: 32 - len(chosen)])
    rng.shuffle(chosen)
    build = ROOT / "build"
    build.mkdir(parents=True, exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="recovery_discovery_train_", dir=build))
    public = []
    private = []
    for i, (case, pub) in enumerate(chosen, 1):
        key = f"T{i:02}"
        public.append(dict(id=key, **pub))
        private.append(dict(id=key, case=case))
    write(out / "training.json", public)
    write(
        out / "private.json",
        dict(
            seed=TRAIN_SEED,
            bench_sha256=BENCH_SHA,
            v3_sha256=V3_SHA,
            training_sha256=sha(out / "training.json"),
            items=private,
        ),
    )
    print(out / "training.json")


def feedback(bench, private, policy_path, expected, output):
    if sha(policy_path) != expected:
        raise ValueError("author policy digest mismatch")
    policy = bench.checked_policy(policy_path)
    data = json.loads(private.read_text())
    if data["bench_sha256"] != BENCH_SHA or data["v3_sha256"] != V3_SHA:
        raise ValueError("training provenance mismatch")
    training = private.parent / "training.json"
    if sha(training) != data["training_sha256"]:
        raise ValueError("training digest mismatch")
    public = []
    for entry in data["items"]:
        result, _ = execute(bench, entry["case"], policy)
        public.append(dict(id=entry["id"], **result))
    write(output, public)
    print(output)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--generate", action="store_true")
    p.add_argument("--private", type=Path)
    p.add_argument("--policy", type=Path)
    p.add_argument("--sha256")
    p.add_argument("--output", type=Path)
    a = p.parse_args()
    bench, study = load()
    if a.generate:
        generate(bench, study)
    elif all((a.private, a.policy, a.sha256, a.output)):
        feedback(bench, a.private, a.policy, a.sha256, a.output)
    else:
        p.error("use --generate or --private --policy --sha256 --output")


if __name__ == "__main__":
    main()
