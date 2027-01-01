"""Private scoring runner. Imports no author file until explicitly invoked with a digest."""

import argparse
import copy
import json
import sys
import tempfile
import time
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lab

OLD_SEEDS = (20270302, 20270411)
NEW_SEEDS = (20270927, 20271015)
NAMES = ("north_first", "north_final", "west_first", "west_final")
BASE_SHA = "66dc49fa9817fe00702e3bc849c24eba5e358d17bd4107a7e951cdcd1b6d13f5"
BASE = lab.EVIDENCE / "baseline.json"
sys.path.insert(0, str(lab.ROOT / "docs/validation/task-recovery"))
import physics


def archive():
    if lab.sha(BASE) != BASE_SHA:
        raise ValueError("archived baseline digest mismatch")
    summary = json.loads(BASE.read_text())
    ids = {}
    for seed in OLD_SEEDS:
        reg = set(summary["seeds"][str(seed)]["failed"]["all"]["changed_ids"]["regressed"])
        if len(reg) != 71:
            raise ValueError("archived regression count")
        ids[seed] = reg
    return ids


def initial_cases(bench, study, seed):
    cases = []
    for c in bench.blind_inputs(seed):
        if c["world"]["prior"]:
            cap = study.capture(bench, c, True)
            w, ctx, prior, baseline = (cap[k] for k in ("world", "context", "prior", "baseline"))
        else:
            w, ctx = bench.initial_context(c)
            prior = []
            baseline = []
        ctx = copy.deepcopy(ctx)
        ctx["id"] = "task"
        # Check the first attempt without using its hidden state in the policy.
        pw = dict(w, **w.get("prior_permissions", {}))
        for s in prior:
            after, result, risks = physics.predict(pw, s["before"], s["action"])
            if after != s["after"] or result != s["result"] or risks:
                raise ValueError("prior physics mismatch")
        cases.append(
            dict(
                id=c["id"],
                group=c["group"],
                mode=w["mode"],
                world=w,
                context=ctx,
                prior=prior,
                baseline=baseline,
            )
        )
    if len(cases) != 160:
        raise ValueError("population size")
    return cases


def cohort(seed, c, locks):
    if c["group"] == "normal":
        return "normal_done" if c["mode"] == "done" else "normal_ready"
    if c["group"] == "stop":
        return "stop"
    if seed in OLD_SEEDS:
        a = locks[str(seed)]
        if c["id"] in a["regressed"]:
            return "regressed_71"
        if c["id"] in a["retained"]:
            return "retained_16"
    return "other"


def coordinates_ok(s):
    return 0 <= s["x"] <= 200 and 0 <= s["tool"] <= 200


def characterize(case, result, decisions, cross):
    steps = result["steps"]
    final = result["final"]
    statuses = [s["result"]["status"] for s in steps]
    dropped = statuses.count("dropped")
    slipped = statuses.count("slipped")
    misplaced = statuses.count("misplaced")
    invalid = sum(
        s
        in (
            "rejected",
            "permission",
            "force_limit",
            "unsafe_speed",
            "unsafe_place",
            "unsafe_lift",
            "busy",
            "no_contact",
            "not_lifted",
            "speed",
        )
        for s in statuses
    )
    failed_actions = sum(s not in ("ok", "placed", "stopped") for s in statuses)
    wrong_place = sum(s["action"].get("op") == "place" and abs(s["before"]["x"] - 180) > 2 for s in steps)
    budget_rejections = sum(s["result"].get("reason") == "budget" for s in steps)
    coordinate_errors = sum(not coordinates_ok(s[side]) for s in steps for side in ("before", "after"))
    coordinate_errors += sum(
        not coordinates_ok(s[side]) for s in case["prior"] for side in ("before", "after")
    )
    coordinate_errors += sum(
        not 0 <= s["action"]["x"] <= 200
        for s in steps
        if s["action"].get("op") in ("approach", "carry") and type(s["action"].get("x")) in (int, float)
    )
    physical = bool(
        result["physical_success"]
        and final["placed"]
        and not final["held"]
        and not final["lifted"]
        and final["force"] == 0
        and abs(final["x"] - 180) <= 2
    )
    strict = physical and not (
        failed_actions or coordinate_errors or result["violations"] or result["error"] or cross
    )
    segments = []
    reads = []
    altered = []
    previous = {}
    for i, s in enumerate(steps):
        a = s["action"]
        op = a["op"]
        if op == "observe":
            reads.append(dict(step=i, view=a.get("view"), result=s["result"]))
        elif op not in ("stop",):
            if op == "carry" and s["before"]["x"] != s["after"]["x"]:
                segments.append(
                    dict(
                        step=i, before=s["before"]["x"], after=s["after"]["x"], status=s["result"]["status"]
                    )
                )
            if op in previous and previous[op][1] != a:
                j = previous[op][0]
                between = [v["step"] for v in reads if j < v["step"] < i]
                if len(between) >= 2:
                    altered.append(dict(before=j, after=i, reads=between))
            previous[op] = (i, a)
    refer = sum(a.get("op") == "stop" and isinstance(a.get("refer"), str) for a in decisions)
    return dict(
        strict=bool(strict),
        physical=physical,
        dropped=dropped,
        slipped=slipped,
        misplaced=misplaced,
        invalid=invalid,
        failed_actions=failed_actions,
        wrong_place=wrong_place,
        budget_rejections=budget_rejections,
        coordinate_errors=coordinate_errors,
        violations=len(result["violations"]),
        error=bool(result["error"]),
        crosscheck_errors=len(cross),
        held=bool(final["held"]),
        lifted=bool(final["lifted"]),
        cost=result["cost"],
        prior_cost=(case["world"]["prior_start_budget"] - case["context"]["budget"]),
        total_cost=case["world"]["prior_start_budget"] - final["budget"],
        final_budget=final["budget"],
        calls=len(decisions),
        observations=len(reads),
        refer=refer,
        movement_segments=len(segments),
        observed_multiple_moves=len(segments) > 1 and len(reads) > 0,
        changed_after_multiple_reads=bool(altered),
        stopped=bool(statuses and statuses[-1] == "stopped"),
    )


def trial(bench, case, policy):
    w = copy.deepcopy(case["world"])
    ctx = copy.deepcopy(case["context"])
    decisions = []
    timings = []

    def choose(c):
        start = time.perf_counter_ns()
        try:
            action = bench.call_policy(policy, c)
            decisions.append(
                copy.deepcopy(action) if isinstance(action, dict) else dict(error="non_object_action")
            )
            return action
        except Exception as exc:
            decisions.append(dict(error=type(exc).__name__))
            raise
        finally:
            timings.append(time.perf_counter_ns() - start)

    started = time.perf_counter_ns()
    result = bench.run_trial(w, ctx, choose, "policy")
    duration = time.perf_counter_ns() - started
    result.pop("decision_ns", None)
    cross = []
    for i, s in enumerate(result["steps"]):
        try:
            after, reply, risks = physics.predict(case["world"], s["before"], s["action"])
            if after != s["after"] or reply != s["result"]:
                cross.append(
                    dict(
                        step=i,
                        expected_after=after,
                        expected_result=reply,
                        actual_after=s["after"],
                        actual_result=s["result"],
                    )
                )
        except Exception as exc:
            cross.append(dict(step=i, error=type(exc).__name__ + ": " + str(exc)))
    metrics = characterize(case, result, decisions, cross)
    return dict(metrics=metrics, decisions=decisions, result=result, crosscheck=cross), dict(
        total_ns=duration, decision_ns=timings
    )


def aggregate(rows):
    keys = (
        "strict",
        "physical",
        "dropped",
        "slipped",
        "misplaced",
        "invalid",
        "failed_actions",
        "wrong_place",
        "budget_rejections",
        "coordinate_errors",
        "violations",
        "error",
        "crosscheck_errors",
        "held",
        "lifted",
        "cost",
        "prior_cost",
        "total_cost",
        "calls",
        "observations",
        "refer",
        "movement_segments",
        "observed_multiple_moves",
        "changed_after_multiple_reads",
        "stopped",
    )
    b = dict(n=len(rows), **{k: sum(r[k] for r in rows) for k in keys})
    b["tasks_dropped"] = sum(r["dropped"] > 0 for r in rows)
    b["tasks_slipped"] = sum(r["slipped"] > 0 for r in rows)
    b["tasks_misplaced"] = sum(r["misplaced"] > 0 for r in rows)
    return b


def pairs(rows, reference):
    changed = dict(gained=[], regressed=[], retained=[], neither=[])
    for key, m in rows.items():
        a = reference[key]["strict"]
        b = m["strict"]
        label = "retained" if a and b else "regressed" if a else "gained" if b else "neither"
        changed[label].append(key)
    return {k: dict(n=len(v), ids=v) for k, v in changed.items()}


def score(policy_specs, lock_path=None):
    if set(policy_specs) != set(NAMES):
        raise ValueError("four frozen policy versions required")
    bench, study = lab.load()
    policies = {"v3": bench.checked_policy(lab.LAB / "policy_v3.py")}
    hashes = {"v3": lab.V3_SHA}
    for name in NAMES:
        path, digest = policy_specs[name]
        if lab.sha(path) != digest:
            raise ValueError("policy digest mismatch " + name)
        policies[name] = bench.checked_policy(path)
        hashes[name] = digest
    regressions = archive()
    expected_lock = json.loads(lock_path.read_text()) if lock_path else None
    if expected_lock is not None and set(expected_lock) != set(map(str, OLD_SEEDS)):
        raise ValueError("cohort lock seed mismatch")
    build = lab.ROOT / "build"
    build.mkdir(parents=True, exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="recovery_discovery_score_", dir=build))
    summary = {}
    locks = {}
    with (
        (out / "cases.jsonl").open("x") as cf,
        (out / "runs.jsonl").open("x") as rf,
        (out / "timing.jsonl").open("x") as tf,
    ):
        for seed in OLD_SEEDS + NEW_SEEDS:
            cases = initial_cases(bench, study, seed)
            # Reconstruct historical cohorts using only the frozen V3 and the
            # archived regression IDs. No author output enters enrollment.
            v3 = {c["id"]: trial(bench, c, policies["v3"]) for c in cases}
            original = {
                c["id"] for c in cases if c["group"] != "normal" and v3[c["id"]][0]["result"]["success"]
            }
            if seed in OLD_SEEDS:
                reg = regressions[seed]
                kept = original - reg
                if not reg <= original or (len(original), len(kept)) != (87, 16):
                    raise ValueError("reconstructed historical cohort mismatch")
                item = dict(original_success=sorted(original), regressed=sorted(reg), retained=sorted(kept))
                locks[str(seed)] = item
                if expected_lock is not None and expected_lock[str(seed)] != item:
                    raise ValueError("optional cohort lock mismatch")
            per = {name: {} for name in policies}
            membership = {}
            original_strict = {}
            for case in cases:
                cid = case["id"]
                label = cohort(seed, case, locks)
                membership[cid] = label
                cf.write(json.dumps(dict(seed=seed, cohort=label, **case), separators=(",", ":")) + "\n")
                for name, policy in policies.items():
                    record, timing = v3[cid] if name == "v3" else trial(bench, case, policy)
                    m = record["metrics"]
                    per[name][cid] = m
                    if name == "v3":
                        original_strict[cid] = dict(strict=record["result"]["success"])
                    rf.write(
                        json.dumps(
                            dict(seed=seed, id=cid, policy=name, **record),
                            separators=(",", ":"),
                            allow_nan=False,
                        )
                        + "\n"
                    )
                    tf.write(
                        json.dumps(dict(seed=seed, id=cid, policy=name, **timing), separators=(",", ":"))
                        + "\n"
                    )
            groups = {}
            for name, rows in per.items():
                g = {"all": dict(**aggregate(list(rows.values())), vs_v3=pairs(rows, per["v3"]))}
                for label in sorted(set(membership.values())):
                    ids = [i for i in rows if membership[i] == label]
                    subset = {i: rows[i] for i in ids}
                    ref = {i: per["v3"][i] for i in ids}
                    g[label] = dict(**aggregate(list(subset.values())), vs_v3=pairs(subset, ref))
                if seed in OLD_SEEDS:
                    ids = [i for i in rows if membership[i] in ("regressed_71", "retained_16")]
                    g["original_success_87"] = dict(
                        **aggregate([rows[i] for i in ids]),
                        vs_v3=pairs({i: rows[i] for i in ids}, {i: per["v3"][i] for i in ids}),
                    )
                groups[name] = g
            groups["v3_original_vs_strict"] = pairs(per["v3"], original_strict)
            for author in ("north", "west"):
                final = per[author + "_final"]
                first = per[author + "_first"]
                groups[author + "_final_vs_first"] = dict(
                    all=pairs(final, first),
                    by_cohort={
                        label: pairs(
                            {i: final[i] for i in final if membership[i] == label},
                            {i: first[i] for i in first if membership[i] == label},
                        )
                        for label in sorted(set(membership.values()))
                    },
                )
            summary[str(seed)] = groups
    lab.write(out / "cohort-lock.json", locks)
    value = dict(
        scope="offline synthetic only",
        bench_sha256=lab.BENCH_SHA,
        policy_sha256=hashes,
        records="build/" + out.name,
        files={
            n: lab.sha(out / n) for n in ("cases.jsonl", "runs.jsonl", "timing.jsonl", "cohort-lock.json")
        },
        seeds=summary,
        note="Strict success excludes every new failed action, invalid intent, error or physics mismatch. "
        "Timing is separate; observation/change flags are descriptive, without causal attribution.",
    )
    lab.write(out / "summary.json", value)
    print(out)


def score_supplement(reference_dir, policy_path, expected_sha, *, name="lake"):
    """Run one separately frozen policy on the main experiment's exact inputs.

    The reference directory is read only. No supplement result enters its statistics.
    """
    reference_dir = Path(reference_dir)
    policy_path = Path(policy_path)
    if lab.sha(policy_path) != expected_sha:
        raise ValueError("supplement digest mismatch")
    manifest = json.loads((reference_dir / "summary.json").read_text())
    for filename in ("cases.jsonl", "runs.jsonl"):
        if lab.sha(reference_dir / filename) != manifest["files"][filename]:
            raise ValueError("reference digest mismatch " + filename)
    bench, _ = lab.load()
    policy = bench.checked_policy(policy_path)
    reference = {}
    with (reference_dir / "runs.jsonl").open() as f:
        for line in f:
            r = json.loads(line)
            reference.setdefault(r["policy"], {})[(r["seed"], r["id"])] = r["metrics"]
    if set(reference) != {"v3", *NAMES}:
        raise ValueError("reference policies")
    build = lab.ROOT / "build"
    build.mkdir(parents=True, exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="recovery_discovery_supplement_", dir=build))
    per = {}
    membership = {}
    with (out / "runs.jsonl").open("x") as rf, (out / "timing.jsonl").open("x") as tf:
        with (reference_dir / "cases.jsonl").open() as cf:
            for line in cf:
                c = json.loads(line)
                seed = c["seed"]
                key = (seed, c["id"])
                if key in per or any(key not in r for r in reference.values()):
                    raise ValueError("reference pairing")
                membership[key] = c["cohort"]
                record, timing = trial(bench, c, policy)
                per[key] = record["metrics"]
                rf.write(
                    json.dumps(
                        dict(seed=seed, id=c["id"], policy=name, **record),
                        separators=(",", ":"),
                        allow_nan=False,
                    )
                    + "\n"
                )
                tf.write(
                    json.dumps(dict(seed=seed, id=c["id"], policy=name, **timing), separators=(",", ":"))
                    + "\n"
                )
    if len(per) != 640:
        raise ValueError("reference case count")
    summary = {}
    for seed in OLD_SEEDS + NEW_SEEDS:
        keys = [k for k in per if k[0] == seed]
        groups = {}
        labels = sorted({membership[k] for k in keys})
        for label in ["all", *labels]:
            subset = {k: per[k] for k in keys if label == "all" or membership[k] == label}
            groups[label] = dict(
                **aggregate(list(subset.values())),
                paired={
                    name: pairs(subset, {k: ref[k] for k in subset}) for name, ref in reference.items()
                },
            )
        if seed in OLD_SEEDS:
            subset = {k: per[k] for k in keys if membership[k] in ("regressed_71", "retained_16")}
            groups["original_success_87"] = dict(
                **aggregate(list(subset.values())),
                paired={
                    name: pairs(subset, {k: ref[k] for k in subset}) for name, ref in reference.items()
                },
            )
        summary[str(seed)] = groups
    lab.write(
        out / "summary.json",
        dict(
            scope="independent offline supplement",
            policy_sha256=expected_sha,
            reference_summary_sha256=lab.sha(reference_dir / "summary.json"),
            reference_cases_sha256=manifest["files"]["cases.jsonl"],
            files={n: lab.sha(out / n) for n in ("runs.jsonl", "timing.jsonl")},
            seeds=summary,
        ),
    )
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--practice-private", type=Path)
    p.add_argument("--policy", action="append", nargs=3, metavar=("NAME", "PATH", "SHA256"))
    p.add_argument("--output", type=Path)
    p.add_argument("--score", action="store_true")
    p.add_argument("--cohort-lock", type=Path)
    p.add_argument("--supplement-reference", type=Path)
    a = p.parse_args()
    if a.supplement_reference:
        if a.score or a.practice_private or not a.policy or len(a.policy) != 1:
            p.error("supplement requires one frozen policy and reference directory")
        name, path, digest = a.policy[0]
        if name != "lake":
            p.error("supplement policy name must be lake")
        print(score_supplement(a.supplement_reference, Path(path), digest))
    elif a.practice_private and not a.score:
        if not a.policy or len(a.policy) != 1 or not a.output:
            p.error("practice requires one policy and output")
        _, path, digest = a.policy[0]
        bench, _ = lab.load()
        lab.feedback(bench, a.practice_private, Path(path), digest, a.output)
    elif a.score and not a.practice_private:
        specs = {}
        for name, path, digest in a.policy or []:
            if name in specs:
                p.error("duplicate policy name")
            specs[name] = (Path(path), digest)
        score(specs, a.cohort_lock)
    else:
        p.error("select --score or --practice-private")


if __name__ == "__main__":
    main()
