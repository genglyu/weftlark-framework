"""Recreate paired practice feedback and replay only the frozen programs."""

import argparse
import copy
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
OLD = HERE.parent / "recovery-discovery"
sys.path[:0] = [str(HERE), str(OLD)]
import audit
import compare_pairs
import lab
import lab_pairs
import lab_score
import report


def read(p):
    return json.loads(p.read_text())


def check(value, expected, note):
    if value != expected:
        raise ValueError(f"mismatch: {note}")


def run(script, *args):
    return subprocess.check_output([sys.executable, "-IB", script, *args], text=True).strip()


def reference():
    """Regenerate the four batches and verify against the historical runs."""
    specs = read(OLD / "pins.json")["policies"]
    command = ["--score", "--cohort-lock", OLD / "cohort-lock.json"]
    for name in lab_score.NAMES:
        actor, version = name.split("_")
        command.extend(("--policy", name, OLD / actor / (version + ".py"), specs[name]))
    directory = Path(run(OLD / "lab_score.py", *command))
    check(
        lab.sha(directory / "runs.jsonl"), read(OLD / "results.json")["main"]["runs_sha256"], "original V3"
    )
    return directory


def challenge(cases, seed):
    """Keep the original 71 intact. A second synthetic branch is never a new main case."""
    items = []
    for (s, key), original in cases.items():
        if s != seed or original["cohort"] != "regressed_71":
            continue
        check(original["world"]["decay"], 0, "original regime")
        if any(r["action"]["op"] == "carry" for r in original["prior"]):
            raise ValueError("existing displacement")
        twin = copy.deepcopy(original)
        twin["world"]["decay"] = 0.02
        items.append(dict(source_id=key, rate=0.02, cases=[original, twin]))
    check(len(items), 71, "historical paired controls")
    return items


def practice(directory, version, path, sha, feedback):
    d = directory / version
    lab_pairs.feedback(directory / "private.json", path, sha, d)
    for file in ("pairs", "training"):
        check(lab.sha(d / (file + ".json")), feedback[file], version + " " + file)
    pairs = read(d / "pairs.json")
    rows = [item for pair in pairs for item in pair]
    changes = [compare_pairs.divergence(a["trace"], b["trace"]) for a, b in pairs]
    return dict(
        old=report.training(d / "training.json"),
        delivered=sum(r["score"]["delivered"] for r in rows),
        held=sum(r["score"]["holding"] for r in rows),
        dropped=sum(s["result"]["status"] == "dropped" for r in rows for s in r["trace"]),
        difference=dict(Counter(c["kind"] for c in changes)),
        changed=sum(c["choice_changed"] for c in changes),
    )


def overview(reference_dir, directory, cases, name, sha):
    """Reassess outcomes and the pre-existing necessary condition independently."""
    totals = {}
    records = {}
    for row in audit.lines(directory / "runs.jsonl"):
        check(row["policy"], name, "author revision")
        key = row["seed"], row["id"]
        if key in records:
            raise ValueError("duplicate task")
        case = cases[key]
        outcome = audit.outcome(case, row)
        metrics = row["metrics"]
        for field, value in outcome.items():
            check(metrics[field], value, str(key) + field)
        checks, mid = audit.coverage(case, row["result"])
        steps = row["result"]["steps"]
        held = metrics["held"]
        stats = dict(
            n=1,
            success=metrics["strict"],
            covered=bool(metrics["strict"] and checks and set(checks) == {"pass"}),
            carry=bool(checks),
            read_between=mid,
            held=held,
            cost=metrics["total_cost"],
            dropped=metrics["dropped"],
            slipped=metrics["slipped"],
            misplaced=metrics["misplaced"],
            refer=metrics["refer"],
            refer_held=bool(metrics["refer"] and held),
            before_motion=bool(
                metrics["refer"] and all(s["action"]["op"] in ("observe", "stop") for s in steps)
            ),
            after_loss=bool(metrics["refer"] and (metrics["dropped"] or metrics["slipped"])),
            violations=metrics["violations"],
            invalid=metrics["invalid"],
            error=metrics["error"],
            crosscheck_errors=metrics["crosscheck_errors"],
        )
        for label in ["all", case["cohort"]]:
            totals.setdefault(str(key[0]), {}).setdefault(label, Counter()).update(stats)
        records[key] = row["metrics"]
    check(set(records), set(cases), "all cases")
    details = read(directory / "summary.json")
    check(details["policy_sha256"], sha, "author digest")
    check(details["reference_cases_sha256"], lab.sha(reference_dir / "cases.jsonl"), "case identities")
    for seed, groups in totals.items():
        for name, group in groups.items():
            old = details["seeds"][seed][name]
            check(group["success"], old["strict"], "independent scoring")
            check(group["cost"], old["total_cost"], "cost")
        delta = details["seeds"][seed]["all"]["paired"]["v3"]
        groups["gained_vs_v3"] = delta["gained"]["ids"]
        groups["lost_vs_v3"] = delta["regressed"]["ids"]
    return dict(runs=lab.sha(directory / "runs.jsonl"), seeds=totals), records


def paired(bench, policy, batch, out, expected=None):
    stats, records = compare_pairs.compare(bench, policy, batch)
    if expected is not None:
        for pair in records:
            check(pair["benign"]["run"]["metrics"], expected[pair["source_id"]], "paired original")
    with out.open("x") as stream:
        for record in records:
            stream.write(json.dumps(record, separators=(",", ":"), allow_nan=False) + "\n")
    return dict(
        counts=stats["counts"],
        difference=stats["first_difference"],
        views=stats["differing_views"],
        hazard=stats["sides"]["hazard"],
        sha256=lab.sha(out),
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--export", type=Path, help="write a new result file instead of comparing")
    args = p.parse_args()
    pins = read(HERE / "pins.json")
    for file, sha in pins["briefs"].items():
        check(lab.sha(HERE / file), sha, file)
    source = {}
    for name, sha in pins["versions"].items():
        actor, revision = name.split("_")
        path = HERE / actor / (revision + ".py")
        check(lab.sha(path), sha, name)
        source[name] = (path, sha)
    d = Path(json.loads(run(HERE / "lab_pairs.py", "--generate", "--local"))["directory"])
    print("Pair records", d, flush=True)
    result = {"practice": {}, "versions": {}}
    for name, feedback in pins["feedback"].items():
        result["practice"][name] = practice(d, name, *source[name], feedback)
    ref = reference()
    print("Original cases", ref, flush=True)
    cases = {(row["seed"], row["id"]): row for row in audit.lines(ref / "cases.jsonl")}
    check(len(cases), 640, "case count")
    bench, _ = lab.load()
    held_out = lab_pairs.generate_holdouts()
    original = {seed: challenge(cases, seed) for seed in lab_score.OLD_SEEDS}
    for seed, batch in held_out.items():
        lab.write(d / f"cases-{seed}.json", batch)
    command = ["--run", "--reference", ref]
    for name, (path, sha) in source.items():
        command.extend(("--policy", name, path, sha))
    directories = json.loads(run(HERE / "score_pairs.py", *command))
    lab.write(d / "directories.json", directories)
    for name, (path, sha) in source.items():
        version, measurements = overview(ref, Path(directories[name]), cases, name, sha)
        policy = bench.checked_policy(path)
        version["holdout"] = {
            str(s): paired(bench, policy, items, d / f"{name}-{s}.jsonl") for s, items in held_out.items()
        }
        if name.endswith("_final"):
            version["twins"] = {}
            for s, items in original.items():
                same = {key: v for (seed, key), v in measurements.items() if seed == s}
                version["twins"][str(s)] = paired(bench, policy, items, d / f"{name}-{s}.jsonl", same)
        result["versions"][name] = version
    # This informed comparison cannot enter the blind authors' results.
    import check_control

    result["control"] = check_control.evaluate(bench, original, held_out, d)
    if args.export:
        lab.write(args.export, result)
    else:
        check(result, read(HERE / "results.json"), "paired replay")
        print("All public feedback, task outcomes, comparisons and record digests agree.")


if __name__ == "__main__":
    main()
