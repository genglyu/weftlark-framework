"""Score frozen programs on original, new and matched starts. Python standard library."""

import argparse
import copy
import sys
import tempfile
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import exercise
from exercise import HELD, HERE, OLD, REV, TWIN, check, evaluate, lab, lab_score, material, read

sys.path.insert(0, str(REV))
from reproduce import SEEDS, line, select_at_entry

FRESH = (20280411, 20280630)
RATES = {"slow": 0.002, "fast": 0.02}
AUTHORS = ("s", "t", "u")
NAMES = (*OLD, "p_legacy", *AUTHORS)


def replay_practice(directory, pins):
    root = directory / "exercise"
    public = exercise.prepare(root)
    check(
        {str(p.relative_to(public)): lab.sha(p) for p in public.rglob("*") if p.is_file()},
        pins["public"],
        "practice packet and frozen reference code",
    )
    cases = read(root / "private.json")
    check(lab.sha(root / "private.json"), pins["practice"], "practice starts")
    result = {}
    for name, submission in pins["authors"].items():
        summaries = {}
        for version, mark in submission["rounds"].items():
            src = HERE / name / (version + ".py")
            check(lab.sha(src), mark["sha"], "submitted source")
            if "error" in mark:
                try:
                    lab.load()[0].checked_policy(src)
                except (SyntaxError, ValueError):
                    summaries[version] = {"error": mark["error"]}
                    continue
                raise ValueError("formerly rejected submission now parsed")
            out = root / name / version
            check(
                exercise.export(cases, src, mark["sha"], out),
                mark["records"],
                "practice feedback",
            )
            scores = Counter()
            for row in read(out / "records.json"):
                scores.update(
                    {
                        k: int(v) if isinstance(v, (bool, int)) else int(v is not None)
                        for k, v in row["score"].items()
                    }
                )
                scores["veto"] += any(p["grade"] != "pass" for p in row["admission"])
            summaries[version] = dict(scores)
        # Unedited source notes refer to the authors' temporary working directories.
        check(lab.sha(HERE / name / "final.md.txt"), submission["notes"], "author's notes")
        chosen = submission["chosen"]
        check("records" in submission["rounds"][chosen], True, "valid final")
        check(
            lab.sha(HERE / name / "final.py"),
            submission["rounds"][chosen]["sha"],
            "selected round",
        )
        result[name] = summaries
    return result


def populations(bench, study, directory):
    locks = read(REV.parent / "recovery-discovery/cohort-lock.json")
    prior = read(REV / "results.json")
    cases = {}
    challenges = []
    for seed in SEEDS + FRESH:
        batch = {}
        for c in lab_score.initial_cases(bench, study, seed):
            c["cohort"] = lab_score.cohort(seed, c, locks)
            batch[c["id"]] = c
            if c["cohort"] == "regressed_71":
                check(c["baseline"], [], "unexpected historical samples")
                for label, rate in RATES.items():
                    twin = copy.deepcopy(c)
                    twin["world"]["decay"] = rate
                    material.resolution.only_decay(c, twin, rate)
                    challenges.append(dict(suite=label, seed=seed, id=c["id"], case=twin))
        check(len(batch), 160, "population")
        cases[seed] = batch
    check(len(challenges), 284, "two rates on 142 starts")
    lab.write(directory / "old.json", {k: cases[k] for k in SEEDS})
    check(lab.sha(directory / "old.json"), prior["cases"], "original cases, fees and evidence")
    lab.write(directory / "cases.json", cases)
    old = material.generate(material.HOLDOUT, 32)["pairs"]
    lab.write(directory / "previous_pairs.json", old)
    check(lab.sha(directory / "previous_pairs.json"), prior["holdout"], "former challenge")
    for pair in old:
        a, b = sorted(pair["cases"], key=lambda c: c["world"]["decay"])
        material.resolution.only_decay(a, b, pair["rate"])
        for label, case in (("stable", a), ("changed", b)):
            challenges.append(
                dict(suite=label, seed=pair["seed"], id=pair["source_id"], case=case)
            )
    lab.write(directory / "challenges.json", challenges)
    return cases, challenges


def classify(case, item):
    detail = item["detail"]
    steps = item["live"]["result"]["steps"]
    metrics = item["live"]["metrics"]
    released, located = exercise.observations(case, steps)
    delivered = detail["new_delivery"]
    verified = delivered and released and located
    # Look for other checks that might have been displaced by the extra reads.
    carries = [i for i, step in enumerate(steps) if step["action"]["op"] == "carry"]
    grasp = next((i for i, s in enumerate(steps) if s["action"]["op"] == "grasp"), len(steps))
    lift = next((i for i, s in enumerate(steps) if s["action"]["op"] == "lift"), len(steps))
    before_lift = any(
        s["result"].get("view") == "contact"
        and s["result"]["value"]["valid"]
        and s["result"]["value"]["force"] > 0
        for s in steps[grasp + 1 : lift]
    )
    lifted = any(
        step["result"].get("view") == "motion"
        and step["result"]["value"].get("held") is True
        and step["result"]["value"].get("lifted") is True
        for step in (steps[: carries[0]] if carries else [])
    )
    place = next((i for i, s in enumerate(steps) if s["action"]["op"] == "place"), len(steps))
    pose_before_release = any(
        step["result"].get("view") == "pose"
        and abs(step["result"]["value"]["x"] - case["context"]["station"]) <= 2
        and step["result"]["value"]["confidence"] >= 0.8
        for step in (steps[carries[-1] + 1 : place] if carries else [])
    )
    m = dict(detail)
    m.update(
        confirmed=verified,
        kept_done=detail["delivered"] and not delivered,
        unconfirmed=delivered and not verified,
        release_only=delivered and released and not located,
        pose_only=delivered and located and not released,
        neither=delivered and not (released or located),
        held_refer=detail["held"] and bool(detail["referred"]),
        held_raised=detail["held"] and metrics["lifted"],
        still_owned=detail["held"] or metrics["lifted"],
        referred_before_action=detail["no_physical_action"] and bool(detail["referred"]),
        placed_at_origin=bool(detail["misplaced"])
        and item["live"]["result"]["final"]["x"]
        == case["context"]["observations"]["pose"]["x"],
        cost_after_entry=metrics["cost"],
        fee_if_confirmed=metrics["cost"] if verified else 0,
        out_of_points=verified and metrics["final_budget"] == 0,
        prelift_contact=delivered and before_lift,
        lifted_read=delivered and lifted,
        preplace_read=delivered and pose_before_release,
        pre_and_post=verified and lifted and pose_before_release,
        all_five=verified and before_lift and lifted and pose_before_release,
        confirmed_refer=verified and bool(detail["referred"]),
        calls=metrics["calls"],
        reads=metrics["observations"],
    )
    return m


def total(rows):
    counter = Counter()
    for r in rows:
        counter.update(r)
    return dict(counter)


def delta(current, base, field="delivered", old_field=None):
    check(set(current), set(base), "paired indices")
    new = {key for key, m in current.items() if m[field]}
    old = {key for key, m in base.items() if m[old_field or field]}
    return dict(retained=len(new & old), gained=sorted(new - old), lost=sorted(old - new))


def compare(rows, reference):
    return dict(
        delivered=delta(rows, reference),
        confirmed=delta(rows, reference, "confirmed"),
        now_confirmed_vs_prior_delivery=delta(rows, reference, "confirmed", "new_delivery"),
    )


def historical(bench, study, name, program, cases, directory, baselines):
    choice = (bench.checked_policy(OLD["v3"]), study) if name == "p_legacy" else None
    path = directory / (name + ".jsonl")
    records = {}
    results = {}
    totals = {"original": Counter(), "fresh": Counter()}
    with path.open("x") as stream:
        for seed, batch in cases.items():
            rows = records[seed] = {}
            for key, case in batch.items():
                fn = select_at_entry(case, program, choice)
                item = evaluate(bench, case, fn)
                line(
                    stream,
                    dict(
                        seed=seed,
                        id=key,
                        cohort=case["cohort"],
                        use_old=fn is not program,
                        **item,
                    ),
                )
                rows[key] = classify(case, item)
            sub = {"all": total(rows.values())}
            for cohort in sorted({c["cohort"] for c in batch.values()}):
                sub[cohort] = total(m for k, m in rows.items() if batch[k]["cohort"] == cohort)
            if seed in HELD:
                sub["held_p"] = total(rows[k] for k in HELD[seed])
            if "regressed_71" in sub:
                check(
                    sub["regressed_71"]["direct_pass"], 0, "unexpected evidence for full trip"
                )
            if name in AUTHORS:
                sub["paired"] = {
                    old: compare(rows, baselines[old][seed])
                    for old in ("v3", "p", "q", "r", "p_legacy")
                }
                sub["vs_ungated_v3"] = delta(
                    rows, baselines["v3"][seed], "delivered", "shadow_delivery"
                )
            totals["original" if seed in SEEDS else "fresh"].update(sub["all"])
            results[str(seed)] = sub
    if name not in AUTHORS:
        old = read(REV / "results.json")
        expected = (
            old["reuse"]["p_final"]
            if choice
            else old["versions"][name + "_final" if name in ("p", "q", "r") else name]
        )
        for seed in SEEDS:
            for label, summary in expected["seeds"][str(seed)].items():
                if label.startswith("vs_"):
                    continue
                for metric, val in summary.items():
                    check(results[str(seed)][label][metric], val, "original " + metric)
    return dict(runs=lab.sha(path), seeds=results, **totals), records


def challenged(bench, name, program, inputs, directory, original):
    path = directory / (name + "-challenges.jsonl")
    groups = {k: Counter() for k in (*RATES, "stable", "changed")}
    with path.open("x") as stream:
        for trial in inputs:
            suite, seed, key, case = (trial[k] for k in ("suite", "seed", "id", "case"))
            # By construction every history ends before the original transport.
            if any(e["action"]["op"] == "carry" for e in case["context"]["history"]):
                raise ValueError("unexpected inherited carry")
            item = evaluate(bench, case, program)
            line(stream, dict(suite=suite, seed=seed, id=key, **item))
            metrics = classify(case, item)
            groups[suite].update(metrics)
            if suite in RATES:
                base = original[seed][key]
                groups[suite].update(
                    both_delivered=metrics["delivered"] and base["delivered"],
                    both_confirmed=metrics["confirmed"] and base["confirmed"],
                    held_instead=metrics["held"] and base["delivered"],
                    misplaced_instead=bool(metrics["misplaced"]) and base["delivered"],
                    first_pass_changed=metrics["first_pass"] != base["first_pass"],
                )
            elif (seed, key) == TWIN:
                groups[suite + "_seen"] = metrics
    return dict(runs=lab.sha(path), **groups)


def trial_suite(directory, pins):
    for path, digest in pins["materials"].items():
        check(lab.sha(HERE / path), digest, path)
    practice = replay_practice(directory, pins)
    bench, study = lab.load()
    cases, extra = populations(bench, study, directory)
    results = dict(
        practice=practice,
        cases=lab.sha(directory / "cases.json"),
        challenges=lab.sha(directory / "challenges.json"),
        versions={},
    )
    records = {}
    for name in NAMES:
        src = (
            HERE / name / "final.py"
            if name in AUTHORS
            else OLD["p" if name == "p_legacy" else name]
        )
        program = bench.checked_policy(src)
        stats, rows = historical(bench, study, name, program, cases, directory, records)
        records[name] = rows
        stats["challenges"] = challenged(bench, name, program, extra, directory, rows)
        results["versions"][name] = stats
        print(name, flush=True)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", type=Path)
    args = parser.parse_args()
    build = lab.ROOT / "build"
    build.mkdir(exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="exit_replay_", dir=build))
    print(root, flush=True)
    report = trial_suite(root, read(HERE / "pins.json"))
    if args.export:
        lab.write(args.export, report)
    else:
        check(report, read(HERE / "results.json"), "replay")
        print("All practice, original, new and matched trials agree.")
