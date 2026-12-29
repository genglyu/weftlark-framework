"""Check the local trigger from delivered samples and the witness from its own evidence."""

import argparse
import csv
from dataclasses import asdict
from pathlib import Path

from weftlark.lock import Archive, canonical, digest, parse, require, verify
from weftlark.sim.native import Action, Attention, Reading

from . import judge, plan
from .admission import assess
from .bench import STEPS, configuration
from .policy import REVIEW, STEP, Catch, Program
from .search import GRID, PRACTICE


def replay(record):
    """Rebuild the sequence without access to simulation truth or undeclared signals."""
    result = record["result"]
    pin = result["pin"]
    events = record["events"]
    witness = judge.Witness()
    witness.observe(0, record["initial"])
    for when, reading in record["checks"]:
        witness.observe(when, reading)
    skill = Catch(Program(**result["program"]))
    expected = []

    def emit(now, op, **kwargs):
        expected.append(dict(now=now, op=op, pin=pin, **kwargs))

    emit(0, "delegate", task="catch", generation=1, goal="inside")
    observations = {e["now"]: e for e in events if e["op"] == "observe"}
    seq = samples = attempts = 0
    reasons = []
    for t in range(0, judge.END + 1, STEP):
        reading = None
        if skill.trigger is None:
            attempts += 1
        if t in observations:
            event = observations[t]
            require(skill.trigger is None, "read_after_trigger")
            require(0 <= event["sampled_ns"] <= t and len(event["values"]) == 1, "wrong_sample")
            reading = Reading(tuple(event["values"]), event["sampled_ns"])
            samples += 1
            emit(t, "observe", sample=samples, **asdict(reading))
        grade = witness.grade(STEP) if t == judge.END else "pass"
        if grade == "pass":
            proposal = skill.step(t, reading)
        else:
            proposal = Attention("miss" if grade == "fail" else "no_witness", REVIEW)
        if proposal is None:
            continue
        if isinstance(proposal, Attention):
            reasons.append(proposal.reason)
            emit(t, "ask", request=1, **asdict(proposal))
            break
        require(isinstance(proposal, Action), "wrong_proposal")
        seq += 1
        emit(t, "propose", seq=seq, sample=samples, **asdict(proposal))
        emit(t, "commit", seq=seq, values=proposal.values, ends_ns=t + STEP)
        emit(t, "ack", seq=seq)

    end = STEPS * STEP
    require(judge.still(record["ledges"], STEP), "unproven_exit")
    proof = witness.assessment(end, STEP, record["final"], stopped=True)
    emit(end, "finish")
    emit(end, "effect", proof=1, sampled_ns=end, error_ns=0, exited=True)
    grade = "unknown"
    if seq:
        emit(
            end,
            "verify",
            target=proof.target,
            constraints=proof.constraints,
            history=proof.history,
        )
        values = (proof.target, proof.constraints, proof.history)
        if "fail" in values:
            grade = "failure"
        elif all(v == "pass" for v in values):
            grade = "success"
    emit(end, "exit", outcome=grade)
    require(canonical(events) == canonical(expected), "changed_events")
    require(record["barriers"] == reasons + ["finished"], "wrong_barrier")
    require([m["reason"] for m in record["diagnostics"]] == reasons, "wrong_diagnostic")
    require(
        all(
            len(d["mask"]) == 9 and all(len(line) == 9 for line in d["mask"])
            for d in record["diagnostics"]
        ),
        "missing_mask",
    )
    final = record["final"]
    detectors = [record["initial"], *[v for _, v in witness.window], final]
    presence_only = witness.presence(STEP) == "pass" and bool(final and final[0])
    ranges = (
        0
        if result["scene"]["fault"] == "stuck_proof"
        else sum(bool(v and v[0]) for v in detectors)
    )
    require(
        result["range_queries"] == ranges
        and result["presence_only"] == presence_only
        and result["trigger_ns"] == skill.trigger
        and result["start_ns"] == skill.start
        and result["dispatches"] == result["receipts"] == seq
        and result["grade"] == grade
        and result["requests"] == reasons
        and result["attention"] == len(reasons)
        and result["diagnostic_rays"] == 81 * len(reasons)
        and result["attempts"] == attempts
        and result["reads"] == (0 if result["scene"]["fault"] == "silent" else attempts)
        and result["witness_queries"] == 2 + len(witness.window)
        and result["ledge_queries"] == 12,
        "changed_result",
    )
    trajectory = record["truth"]
    require([t for t, _ in trajectory] == list(range(STEP, end + 1, STEP)), "missing_truth")
    held = judge.offline(trajectory)
    require(
        held == result["truth"]
        and (grade == "success" and not held) == result["false_release"],
        "wrong_score",
    )
    z = [
        xyz[2] * 1000
        for t, xyz in trajectory
        if seq and skill.start <= t <= skill.start + seq * STEP
    ]
    margin = round(min(min(z) - 69, 126 - max(z)), 3) if z else None
    require(result["clearance_mm"] == margin, "wrong_clearance")


def validate(binding, release, record):
    row = record["result"]
    verify(release, binding, row["pin"], release["artifacts"] | binding["artifacts"])
    require(
        binding["world"] == "simulation"
        and binding["configure"] == configuration()
        and row["run"] == binding["run"]
        and row["release"] == binding["release_id"]
        and digest(canonical(row["scene"])) == binding["artifacts"]["scenario"]
        and digest(canonical(row["program"])) == release["artifacts"]["memory"],
        "wrong_run",
    )
    replay(record)


def local(folder):
    archive = Archive(folder / "objects")
    report = parse((folder / "summary.json").read_bytes())
    seen = set()
    checked = set()

    def get(key):
        return parse(archive.read(key))

    def load(trace):
        require(trace["run"] not in seen, "repeated_run")
        seen.add(trace["run"])
        record = get(trace["evidence"])
        row = record["result"]
        require(row["run"] == trace["run"] and row["engine"] == "mujoco", "wrong_run")
        binding = get(row["pin"])
        release = get(row["release"])
        validate(binding, release, record)
        plant = get(binding["artifacts"]["plant"])
        for ref in (
            *binding["artifacts"].values(),
            *release["artifacts"].values(),
            plant["model"],
        ):
            if ref and ref not in checked:
                archive.read(ref)
                checked.add(ref)
        return row

    promotion = get(report["promotion"])
    review = get(report["review"])
    change = get(report["change"])
    require(
        promotion["review"] == report["review"]
        and review["change"] == report["change"]
        and change["candidate"] == promotion["release_id"]
        and change["parent"] == report["seed"]
        and promotion["previous"] == report["seed"]
        and get(report["rollback"])["previous"] == report["promotion"],
        "wrong_history",
    )
    baseline = get(report["seed"])["release_id"]
    chosen = promotion["release_id"]
    originals = [load(t) for t in change["practice"]]
    require(len(originals) == len(GRID) * len(PRACTICE), "missing_practice")
    for i, row in enumerate(originals):
        require(
            row["scene"] == asdict(PRACTICE[i % len(PRACTICE)])
            and canonical(row["program"]) == canonical(asdict(GRID[i // len(PRACTICE)])),
            "wrong_practice",
        )
    scores = report["scores"]
    require(
        sum(r["truth"] for r in originals) == scores["practice_held"]
        and sum(r["grade"] == "success" for r in originals) == scores["practice_confirmed"]
        and sum(r["false_release"] for r in originals) == scores["range_fp"]
        and sum(r["presence_only"] and not r["truth"] for r in originals)
        == scores["presence_only_fp"],
        "wrong_practice_score",
    )
    pairs = {}
    for side, release in [("before", baseline), ("after", chosen)]:
        rows = pairs[side] = [load(trial[side]) for trial in review["trials"]]
        for trial, scene, row in zip(review["trials"], plan.HOLDOUT, rows, strict=True):
            require(
                plan.group(scene) == trial["group"]
                and row["scene"] == asdict(scene)
                and row["release"] == release
                and trial["finding"] == "pass",
                "wrong_pair",
            )
        require(plan.summary(rows) == scores[side], "wrong_counts")
    rows = pairs["after"]
    domain = archive.read(promotion["domain"])
    require(assess(domain, canonical(report["declared"])) == "pass", "unqualified_release")
    require(len(report["admissions"]) == 3 + len(plan.OUTSIDE), "missing_admission")
    for item in report["admissions"]:
        expected = {"outside_domain": "fail", "domain_unknown": "unknown"}[item["refusal"]]
        require(assess(domain, canonical(item["evidence"])) == expected, "wrong_domain")
    for name, release in (("enabled", chosen), ("restored", baseline)):
        require(load(report[name])["release"] == release, "wrong_release")
    for scene, trace in zip(plan.OUTSIDE, report["outside"], strict=True):
        row = load(trace)
        require(row["scene"] == asdict(scene) and row["release"] == chosen, "wrong_challenge")
        rows.append(row)
    print("MuJoCo", len(seen), "runs verified")
    return get(chosen), rows


def kit(log, release, folder):
    evidence = []
    responses = []
    banner = []
    archive = Archive(folder / "objects")
    with log.open("rb") as stream:
        for line in stream:
            if line.startswith(b"WEFTLARK_TRACE "):
                evidence.append(parse(line.split(b" ", 1)[1]))
            elif line.startswith(b"WEFTLARK "):
                notice = parse(line.split(b" ", 1)[1])
                (responses if "trial" in notice else banner).append(notice)
    require(
        banner[-1].get("done") is True and len(evidence) == len(responses), "missing_completion"
    )
    rows = []
    for i, (scene, trace, report) in enumerate(
        zip(plan.HOLDOUT + plan.OUTSIDE, evidence, responses, strict=True)
    ):
        b, record = trace["binding"], trace["record"]
        row = record["result"]
        validate(b, release, record)
        require(
            row["run"] == f"transfer.{i}"
            and row["scene"] == asdict(scene)
            and row["engine"] == "kit",
            "wrong_trial",
        )
        check = plan.acceptable(row) if i < len(plan.HOLDOUT) else None
        require(
            report == row | dict(trial=i, ok=check, evidence=digest(canonical(record))),
            "changed_trace",
        )
        env = b["artifacts"]
        model = dict(
            engine=row["engine"], version=row["version"], model=digest(trace["model"].encode())
        )
        require(
            env["plant"] == digest(canonical(model))
            and env["calibration"] == digest(canonical(trace["calibration"]))
            and env["adapter"] == digest(Path(__file__).with_name("kit_plant.py").read_bytes()),
            "wrong_environment",
        )
        for key in ("runtime", "scenario", "transport", "calibration"):
            archive.read(env[key])
        rows.append(row)
    scores = plan.summary(rows[: len(plan.HOLDOUT)])
    require(
        not scores["unexpected"]
        and banner[-2] == dict(scores=scores, release=digest(canonical(release))),
        "wrong_transfer_score",
    )
    print("Kit", len(rows), "runs verified")
    return rows


def summary(rows):
    outside = rows[len(plan.HOLDOUT) :]
    valid = rows[: len(plan.HOLDOUT)]
    require(not any(r["false_release"] for r in rows), "false_release")
    result = plan.summary(valid)
    result.update(
        outside=len(outside),
        outside_pass=sum(r["grade"] == "success" for r in outside),
        outside_held=sum(r["truth"] for r in outside),
        outside_unknown=sum(r["grade"] == "unknown" for r in outside),
    )
    return result


def compare(path, left, right):
    def compact(row):
        return [
            row[k]
            for k in (
                "grade",
                "truth",
                "attention",
                "clearance_mm",
                "reads",
                "witness_queries",
                "range_queries",
            )
        ]

    labels = [
        "grade",
        "held",
        "attention",
        "clearance_mm",
        "reads",
        "witness_queries",
        "range_queries",
    ]
    with path.open("x", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(
            ["group", "height_mm", "x_mm", "fault"]
            + [p + "_" + k for p in ("mujoco", "kit") for k in labels]
        )
        for i, (scene, first, second) in enumerate(
            zip(plan.HOLDOUT + plan.OUTSIDE, left, right, strict=True)
        ):
            condition = (
                "regular"
                if i < len(plan.REGULAR)
                else "fault"
                if i < len(plan.HOLDOUT)
                else "outside"
            )
            require(
                first["release"] == second["release"] and first["pin"] != second["pin"],
                "wrong_transfer",
            )
            writer.writerow(
                [
                    condition,
                    scene.height_mm,
                    scene.x_mm,
                    scene.fault,
                    *compact(first),
                    *compact(second),
                ]
            )


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("study", type=Path)
    args.add_argument("--kit-log", type=Path)
    args.add_argument("--comparison", type=Path)
    ns = args.parse_args()
    if ns.comparison and not ns.kit_log:
        args.error("--comparison requires --kit-log")
    release, original = local(ns.study)
    print("MuJoCo", summary(original))
    if ns.kit_log:
        transferred = kit(ns.kit_log, release, ns.study)
        print("Kit", summary(transferred))
        if ns.comparison:
            compare(ns.comparison, original, transferred)
