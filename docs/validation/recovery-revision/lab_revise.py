"""Generate synthetic matched cases and export feedback for one frozen policy."""

import argparse
import copy
import json
import random
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
PAIRS = HERE.parent / "recovery-pairs"
sys.path.insert(0, str(PAIRS))
import check_resolution as resolution
import audit
import lab
import lab_pairs
import lab_score

SEED = 20271202
HOLDOUT = 20271221
RATES = (0.001, 0.002, 0.003, 0.004, 0.005)
C = PAIRS / "c/final.py"
C_SHA = "fad361dbdeade53f9bdd761a5b4f23c34d374bcbe8057d1db16a136a6b33d51d"


def prefix(bench, policy, case):
    """Public input and action at the second carry, before its reply, or None.

    The input contains the full public history and the current balance. Neither
    the source ID nor the external practice label enters the policy call.
    """
    run = resolution.replay(bench, case, policy)
    if len(run.moves) < 2:
        return None
    move = run.moves[1]
    return dict(context=run.inputs[move["index"]], action=move["action"])


def training(bench, study):
    """Restore paid history from original inputs without changing the 32 starting points."""
    _, entries, _ = lab_pairs.training_records()
    cases = {c["id"]: c for c in lab_score.initial_cases(bench, study, lab.TRAIN_SEED)}
    result = []
    for item in entries:
        original = item["case"]
        case = cases[original["id"]]
        if any(case[k] != v for k, v in original.items()):
            raise ValueError("ordinary training case changed")
        result.append(dict(case, public_id=item["id"]))
    return result


def batch(bench, study, policy, seed):
    rng = random.Random(seed)
    candidates = [
        c
        for c in lab_score.initial_cases(bench, study, seed)
        if c["world"]["decay"] == 0
        and study.failed_prior(c)
        and not any(s["action"]["op"] == "carry" for s in c["prior"])
    ]
    rng.shuffle(candidates)
    for case in candidates:
        a = resolution.replay(bench, case, policy)
        if not a.metrics["strict"] or len(a.moves) != 2:
            continue
        first, second = a.moves
        i = second["index"]
        views = {s["result"].get("view") for s in a.steps[first["index"] + 1 : i]}
        if not {"surface", "contact"} <= views or second["action"]["x"] != case["context"]["station"]:
            continue
        rates = list(RATES)
        rng.shuffle(rates)
        for rate in rates:
            twin = copy.deepcopy(case)
            twin["world"]["decay"] = rate
            b = resolution.replay(bench, twin, policy)
            if len(b.moves) != 2 or b.moves[1]["result"]["status"] != "dropped":
                continue
            if resolution.first_difference(a, b) != i:
                continue
            resolution.only_decay(case, twin, rate)
            if second["result"]["status"] != "ok" or b.moves[1]["index"] != i:
                raise ValueError("second carry mismatch")
            sides = [case, twin]
            rng.shuffle(sides)
            yield dict(seed=seed, source_id=case["id"], rate=rate, divergence=i, cases=sides)
            break


def generate(seed=SEED, count=16):
    """Return private cases. For the independent sample use generate(HOLDOUT, 32)['pairs']."""
    if count <= 0 or lab.sha(C) != C_SHA:
        raise ValueError("invalid count or C digest")
    bench, study = lab.load()
    policy = bench.checked_policy(C)
    pairs = []
    for s in range(seed, seed + 100):
        if seed < HOLDOUT <= s:
            raise ValueError("practice enters holdout seeds")
        for pair in batch(bench, study, policy, s):
            pairs.append(pair)
            if len(pairs) == count:
                ids = [f"R{i:02}" for i in range(1, 2 * count + 1)]
                random.Random(seed + 1000000).shuffle(ids)
                for p in pairs:
                    p["ids"] = [ids.pop(), ids.pop()]
                return dict(train=training(bench, study), pairs=pairs)
    raise ValueError("insufficient pairs")


def public(bench, case, policy, ident):
    """Execute every proposal in simulation. Only the finished record carries audit flags."""
    if case["context"]["id"] != "task":
        raise ValueError("policy must receive an anonymous task ID")
    run, _ = lab_score.trial(bench, case, policy)
    result = run["result"]
    checks, _ = audit.coverage(case, result)
    strict = run["metrics"]["strict"]
    score = dict(
        delivered=result["physical_success"],
        holding=result["final"]["held"],
        coverage=checks,
        strict=strict,
        proved=strict and all(c == "pass" for c in checks),
    )
    trace = []
    for s in result["steps"]:
        action = s["action"]
        # Do not pass a previous author's free-text diagnosis to the next author.
        if action["op"] == "stop":
            action = {"op": "stop"}
        trace.append(dict(action=action, result=s["result"], budget=s["after"]["budget"]))
    return dict(id=ident, context=case["context"], trace=trace, score=score)


def export(data, policy_path, digest, out):
    policy_path, out = Path(policy_path), Path(out)
    if lab.sha(policy_path) != digest:
        raise ValueError("policy digest")
    bench, _ = lab.load()
    policy = bench.checked_policy(policy_path)
    train = [public(bench, c, policy, c["public_id"]) for c in data["train"]]
    pairs = [
        [public(bench, c, policy, i) for c, i in zip(p["cases"], p["ids"], strict=True)]
        for p in data["pairs"]
    ]
    out.mkdir(parents=True, exist_ok=False)
    lab.write(out / "training.json", train)
    lab.write(out / "pairs.json", pairs)
    return out


def feedback(private_path, policy_path, digest, out):
    return export(json.loads(Path(private_path).read_text()), policy_path, digest, out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--generate", action="store_true")
    parser.add_argument("--private", type=Path)
    parser.add_argument("--policy", type=Path)
    parser.add_argument("--sha256")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.generate:
        data = generate()
        out = Path(tempfile.mkdtemp(prefix="revision_", dir=lab.ROOT / "build"))
        lab.write(out / "private.json", data)
        print(export(data, C, C_SHA, out / "public"))
    elif all((args.private, args.policy, args.sha256, args.output)):
        print(feedback(args.private, args.policy, args.sha256, args.output))
    else:
        parser.error("provide --generate or --private --policy --sha256 --output")


if __name__ == "__main__":
    main()
