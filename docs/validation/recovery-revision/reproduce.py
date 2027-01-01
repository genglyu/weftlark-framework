"""Replay the authored policies and the informed control from fixed inputs."""

import argparse
import copy
import json
import sys
import tempfile
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lab_revise as material
from review import aggregate, check, delta, evaluate
from lab_revise import lab, lab_score, lab_pairs
from compare_pairs import divergence, public_steps
from test_evidence import expected

OLD = HERE.parent / "recovery-discovery"
SEEDS = (*lab_score.OLD_SEEDS, *lab_score.NEW_SEEDS)


def read(path):
    return json.loads(path.read_text())


def line(stream, value):
    stream.write(json.dumps(value, allow_nan=False, separators=(",", ":")) + "\n")


def practice(data, name, policy, pins, out):
    root = material.export(data, policy, pins["versions"][name], out / name)
    for f in ("training", "pairs"):
        check(lab.sha(root / (f + ".json")), pins["feedback"][name][f], name + " " + f)

    def counts(rows):
        return dict(
            n=len(rows),
            strict=sum(r["score"]["strict"] for r in rows),
            proved=sum(r["score"]["proved"] for r in rows),
            held=sum(r["score"]["holding"] for r in rows),
            dropped=sum(s["result"]["status"] == "dropped" for r in rows for s in r["trace"]),
        )

    pairs = read(root / "pairs.json")
    diffs = [divergence(a["trace"], b["trace"]) for a, b in pairs]
    return dict(
        training=counts(read(root / "training.json")),
        pairs=counts([r for pair in pairs for r in pair]),
        early_difference=sum(d["kind"] == "observation_first" for d in diffs),
        choice_changed=sum(d["choice_changed"] for d in diffs),
    )


def inputs(bench, study, training, held):
    lock = read(OLD / "cohort-lock.json")
    original = lab_score.archive()
    c = bench.checked_policy(material.C)

    def prefix(case):
        ctx = material.prefix(bench, c, case)
        return lab_pairs.encoded(ctx) if ctx else None

    known = {prefix(case) for case in training["train"]}
    known.update(prefix(pair["cases"][0]) for pair in training["pairs"])
    training_seeds = {p["seed"] for p in training["pairs"]}
    if training_seeds & {p["seed"] for p in held}:
        raise ValueError("pair seed overlap")
    cases = {}
    limit = []
    for seed in SEEDS:
        batch = {}
        for case in lab_score.initial_cases(bench, study, seed):
            case["cohort"] = lab_score.cohort(seed, case, lock)
            batch[case["id"]] = case
            if case["cohort"] == "regressed_71":
                known.add(prefix(case))
                # The older whole-route test has no useful historical baseline
                # here. Even the most favorable legal initial grip cannot cover
                # the complete journey in advance under its rate envelope.
                check(case["baseline"], [], "unexpected earlier sample")
                distance = abs(case["context"]["observations"]["pose"]["x"] - 180)
                limit.append((distance, case["world"]["limit"], case["world"]["stiffness"]))
        check(len(batch), 160, "historical group")
        if seed in original:
            check({i for i, t in batch.items() if t["cohort"] == "regressed_71"}, original[seed], "old 71")
        cases[seed] = batch
    check(len(limit), 142, "original denominator")
    shortest = min(a[0] for a in limit)
    force = max(a[1] for a in limit)
    stiffness = max(a[2] for a in limit)
    if shortest * 0.03 < 1 or force * stiffness * 0.01 >= 4.5:
        raise ValueError("direct-route bound no longer established")
    exclusions = []
    check(len({(p["seed"], p["source_id"]) for p in held}), 32, "holdouts")
    for i, pair in enumerate(held):
        a, b = (prefix(case) for case in pair["cases"])
        check(a, b, "prefix before second decision")
        if a is None:
            raise ValueError("missing carry")
        if a in known:
            exclusions.append(i)
        known.add(a)
    return cases, dict(min_distance=shortest, max_force=force, max_stiffness=stiffness), exclusions


def select_at_entry(case, policy, legacy):
    """Optional engineering control. The choice is fixed before the first call."""
    history = case["context"]["history"]
    if (
        not legacy
        or not history
        or history[-1]["action"]["op"] != "carry"
        or history[-1]["result"]["status"] != "dropped"
    ):
        return policy
    v3, study = legacy
    start = len(history)
    baseline = case["baseline"]

    def old(ctx):
        action = v3(ctx)
        if action["op"] == "approach":
            samples = ctx["history"][start:]
            views = {s["result"].get("view") for s in samples if s["result"]["status"] == "ok"}
            if not baseline or not {"identity", "permission", "motion", "pose", "surface"} <= views:
                return {"op": "stop", "refer": "missing direct-route evidence"}
            record = study.prepare_evidence(samples, baseline)
            verdict = expected(record)
            if not verdict or verdict["grade"] != "pass" or verdict["route"]["x"] != action["x"]:
                return {"op": "stop", "refer": "unproved direct route"}
        return action

    return old


def historical(bench, policy, cases, path, baseline=None, previous=None, legacy=None):
    seeds = {}
    identities = {}
    with path.open("x") as f:
        for seed, batch in cases.items():
            rows = {}
            for key, case in batch.items():
                selected = select_at_entry(case, policy, legacy)
                item = evaluate(bench, case, selected)
                line(
                    f,
                    dict(seed=seed, id=key, cohort=case["cohort"], use_old=selected is not policy, **item),
                )
                rows[key] = dict(detail=item["detail"])
            groups = {"all": aggregate(rows.values())}
            for label in sorted({case["cohort"] for case in batch.values()}):
                subset = {k: rows[k] for k, case in batch.items() if case["cohort"] == label}
                groups[label] = aggregate(subset.values())
                if label == "regressed_71":
                    check(groups[label]["direct_pass"], 0, "unexpected full-route evidence")
            if baseline is None:
                if seed in lab_score.OLD_SEEDS:
                    old = read(OLD / "cohort-lock.json")[str(seed)]
                    for field, cohort in [
                        ("delivered", "retained"),
                        ("shadow_delivery", "original_success"),
                    ]:
                        actual = sorted(
                            k
                            for k, r in rows.items()
                            if batch[k]["group"] != "normal" and r["detail"][field]
                        )
                        check(actual, sorted(old[cohort]), "old V3 " + cohort)
            else:
                groups["vs_v3"] = {
                    field: delta(rows, baseline[seed], field) for field in ("delivered", "shadow_delivery")
                }
            if previous is not None:
                groups["vs_c"] = delta(rows, previous[seed], "shadow_delivery")
            seeds[str(seed)] = groups
            identities[seed] = rows
    return dict(seeds=seeds, runs=lab.sha(path)), identities


def contrasted(bench, policy, pairs, skip, path):
    totals = {"all": Counter(), "unseen": Counter()}
    with path.open("x") as f:
        for i, pair in enumerate(pairs):
            a, b = sorted(pair["cases"], key=lambda x: x["world"]["decay"])
            material.resolution.only_decay(a, b, pair["rate"])
            one, two = (evaluate(bench, case, policy) for case in (a, b))
            findings = {}
            counters = Counter(n=1)
            for side, record in (("benign", one), ("twin", two)):
                detail = record["detail"]
                for field in (
                    "first_pass",
                    "no_physical_action",
                    "blocked_first",
                    "blocked_later",
                    "held_on_veto",
                ):
                    counters[side + "_" + field] += detail[field]
            for kind in ("live", "shadow"):
                u, v = one[kind], two[kind]
                left, right = u["metrics"], v["metrics"]
                diff = divergence(public_steps(u), public_steps(v))
                findings[kind] = diff
                observed = diff["kind"] == "observation_first"
                for label, value in dict(
                    benign=left["strict"],
                    twin=right["strict"],
                    both_delivered=left["strict"] and right["strict"],
                    early=observed,
                    changed=observed and diff["choice_changed"],
                    twin_drop=right["dropped"],
                    twin_slip=right["slipped"],
                    twin_held=right["held"],
                    benign_held=left["held"],
                    twin_misplaced=right["misplaced"],
                    twin_violation=right["violations"],
                    twin_error=right["error"],
                    changed_after_delivery_case=left["strict"] and observed and diff["choice_changed"],
                    both_free=not (left["held"] or right["held"]),
                ).items():
                    counters[kind + "_" + label] += value
            totals["all"].update(counters)
            if i not in skip:
                totals["unseen"].update(counters)
            line(
                f,
                dict(
                    seed=pair["seed"],
                    id=pair["source_id"],
                    rate=pair["rate"],
                    kept=i not in skip,
                    benign=one,
                    twin=two,
                    comparison=findings,
                ),
            )
    return dict(**totals, runs=lab.sha(path))


def sensitivity(bench, program, cases, name, version, directory):
    """Reuse the old paired intervention on exactly the two original cohorts."""
    old = read(material.PAIRS / "resolution.json")
    summary = {}
    for seed in lab_score.OLD_SEEDS:
        original = [c for c in cases[seed].values() if c["cohort"] == "regressed_71"]
        check(len(original), 71, "intervention population")
        groups = {}
        for rate in (0.002, 0.02):
            pairs = []
            for a in original:
                b = copy.deepcopy(a)
                b["world"]["decay"] = rate
                pairs.append(dict(seed=seed, source_id=a["id"], rate=rate, cases=[a, b]))
            path = directory / f"{name}-{seed}-{rate}.jsonl"
            result = contrasted(bench, program, pairs, (), path)
            counts = result["all"]
            check(counts["live_benign"], version["seeds"][str(seed)]["regressed_71"]["delivered"], name)
            if name == "c":
                ref = old["historical"][str(seed)]["by_decay"][str(rate)]
                check(counts["shadow_twin"], ref["twin_strict"], "prior ungated delivery")
                check(counts["shadow_changed"], ref["choice_changed_before_loss"], "prior choice")
                drops = ref["probe_drop"] + ref["return_drop"] + ref["continuation_drop"]
                check(counts["shadow_twin_drop"], drops, "prior loss")
            groups[str(rate)] = dict(**counts, runs=result["runs"])
        summary[str(seed)] = groups
    return summary


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--export", type=Path, help="write to a new file instead of verifying the frozen results"
    )
    args = p.parse_args()
    pins = read(HERE / "pins.json")
    for path, digest in pins["materials"].items():
        check(lab.sha(HERE / path), digest, path)
    paths = {"v3": lab.LAB / "policy_v3.py", "c": material.C, "reference": HERE / "reference.py"}
    for name, sha in pins["versions"].items():
        if name not in paths:
            who, version = name.split("_")
            paths[name] = HERE / who / (version + ".py")
        check(lab.sha(paths[name]), sha, name)
    bench, study = lab.load()
    training = material.generate()
    held = material.generate(material.HOLDOUT, 32)["pairs"]
    directory = Path(tempfile.mkdtemp(prefix="revised_runs_", dir=lab.ROOT / "build"))
    print(directory, flush=True)
    cases, direct, skip = inputs(bench, study, training, held)
    lab.write(directory / "holdout.json", held)
    lab.write(directory / "cases.json", cases)
    result = dict(
        whole_route=direct,
        excluded=[[held[i]["seed"], held[i]["source_id"]] for i in skip],
        cases=lab.sha(directory / "cases.json"),
        holdout=lab.sha(directory / "holdout.json"),
        practice={},
        versions={},
        reuse={},
        sensitivity={},
    )
    for name in pins["feedback"]:
        result["practice"][name] = practice(training, name, paths[name], pins, directory)
    baseline = previous = None
    for name, path in paths.items():
        program = bench.checked_policy(path)
        version, ids = historical(bench, program, cases, directory / (name + ".jsonl"), baseline, previous)
        if name == "v3":
            baseline = ids
        if name == "c":
            previous = ids
        version["pairs"] = contrasted(bench, program, held, skip, directory / (name + "-pairs.jsonl"))
        result["versions"][name] = version
        if name == "c" or name.endswith("_final"):
            result["sensitivity"][name] = sensitivity(bench, program, cases, name, version, directory)
        if name.endswith("_final"):
            comparison, changes = historical(
                bench,
                program,
                cases,
                directory / (name + "-reuse.jsonl"),
                baseline,
                previous,
                legacy=(bench.checked_policy(paths["v3"]), study),
            )
            for seed, batch in cases.items():
                for key, case in batch.items():
                    if case["cohort"] == "regressed_71":
                        check(changes[seed][key], ids[seed][key], "original 71 unaffected by old branch")
            result["reuse"][name] = comparison
        print(name, flush=True)
    if args.export:
        lab.write(args.export, result)
    else:
        check(result, read(HERE / "results.json"), "replay")
        print("Practice records, admissions, original outcomes, paired results and digests agree.")


if __name__ == "__main__":
    main()
