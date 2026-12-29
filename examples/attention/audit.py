"""Replay the registered cohorts and summarize actions, decisions and outcomes."""

import argparse
import json
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

from weftlark.lock import Archive, canonical, digest, parse, require

from . import feedback, replay, study
from .bench import TICK, Scene


def metrics(store, row, record):
    events = record["events"]
    scene = row["scene"]
    counts = Counter(e["op"] for e in events)
    commits = [e for e in events if e["op"] == "commit"]
    predictions = [parse(store.read(e["prediction"])) for e in events if e["op"] == "predict"]
    by_tick = {
        e["now"] // TICK: parse(store.read(e["basis"]))["rgb"]
        for e in events
        if e["op"] == "camera"
    }
    travel = 0
    negative = False
    tests = {e["now"]: e for e in events if e["op"] == "test_direction"}
    for pred, cmd in zip(predictions, commits, strict=True):
        sign = parse(store.read(pred["model"]))["sign"]
        last = parse(store.read(pred["basis"]))["commanded_mrad"]
        change = [q // 1000 - v for q, v in zip(cmd["values"], last, strict=True)]
        travel += sum(abs(x) for x in change)
        if cmd["now"] in tests:
            test = tests[cmd["now"]]
            require(
                test["gap_mpx"] > 0
                and change == [test["delta_mrad"], 0]
                and scene["probe_allowed"] is True
                and sign == test["sign"],
                "invalid_probe",
            )
        elif change[0] and sign == -1:
            negative = True
    stable = None
    if row["result"] == "success":
        history = record["history"]
        i = len(history)
        while (
            i > (scene["jump_at"] or 0)
            and history[i - 1]["error_mm"] <= 9
            and history[i - 1]["speed_rad_s"] <= 0.04
        ):
            i -= 1
        require(i + 2 <= len(history), "short_settling")
        stable = i + 2
    return dict(
        row=row,
        frames=by_tick,
        counts=counts,
        tests=list(tests.values()),
        negative=negative,
        first=commits[0]["values"] if commits else None,
        travel=travel,
        stable=stable,
    )


def summarize(items):
    rows = [x["row"] for x in items]
    totals = Counter(r["result"] for r in rows)
    counts = sum((x["counts"] for x in items), Counter())
    stable = [x["stable"] for x in items if x["stable"] is not None]
    return dict(
        n=len(rows),
        success=totals["success"],
        failure=totals["failure"],
        unknown=totals["unknown"],
        physical_pass=sum(r["physical"] == "pass" for r in rows),
        first_conflict=sum(1 in r["contradictions"] for r in rows),
        conflicts=sum(len(r["contradictions"]) for r in rows),
        asked=sum(bool(r["asks"]) for r in rows),
        requests=counts["ask"],
        delivered=counts["advise"],
        resumed=counts["resume"],
        recalls=counts["recall"],
        retests=counts["retest"],
        direction_tests=counts["test_direction"],
        negative_task_model=sum(x["negative"] for x in items),
        writes=counts["commit"],
        frames=counts["camera"],
        median_stable_tick=statistics.median(stable) if stable else None,
        mean_command_travel_mrad=round(statistics.mean(x["travel"] for x in items), 1),
    )


def compare(groups):
    """Check the ambiguous first observation without using it to fit any rule."""
    result = {}
    for other in ("normal", "load1", "load2"):
        before = command = after = 0
        errors = []
        for a, b in zip(groups["reversed.confirm"], groups[other + ".confirm"], strict=True):
            require(a["row"]["scene"]["seed"] == b["row"]["scene"]["seed"], "unpaired")
            before += a["frames"][0] == b["frames"][0]
            command += a["first"] == b["first"]
            after += a["frames"][1] == b["frames"][1]
            errors.append(
                max(abs(x - y) for x, y in zip(a["post_pose"], b["post_pose"], strict=True))
            )
        result[other] = dict(
            initial_equal=before,
            first_command_equal=command,
            after_equal=after,
            largest_marker_gap_px=round(max(errors), 4),
        )
    return result


def paired_tests(groups):
    pairs = 0
    tests = []
    for condition in ("normal", "reversed", "load1", "load2", "load4", "load6"):
        hold = groups[f"new.{condition}.confirm.retest"]
        turn = groups[f"new.{condition}.active.retest"]
        for a, b in zip(hold, turn, strict=True):
            require(
                a["row"]["scene"] | dict(method="active") == b["row"]["scene"]
                and a["first"] == b["first"]
                and a["frames"][0] == b["frames"][0]
                and a["frames"][1] == b["frames"][1],
                "changed_before_test",
            )
            pairs += 1
            tests.extend(b["tests"])
    return dict(
        pairs=pairs,
        tests=len(tests),
        min_gap_mpx=min((e["gap_mpx"] for e in tests), default=None),
        delta_mrad=dict(Counter(str(e["delta_mrad"]) for e in tests)),
    )


def compare_eligibility(groups):
    differences = Counter()
    for suffix in ("normal", "reversed", "load2", "load4", "load6"):
        fitted = groups[f"fitted.{suffix}.active.retest"]
        authored = groups[f"authored.{suffix}.active.retest"]
        for a, b in zip(fitted, authored, strict=True):
            require(
                a["row"]["scene"] == b["row"]["scene"]
                and a["row"]["release"] != b["row"]["release"]
                and a["first"] == b["first"]
                and a["frames"][0] == b["frames"][0]
                and a["frames"][1] == b["frames"][1],
                "changed_pair",
            )
            if a["tests"] and b["tests"]:
                require(
                    a["tests"][0]["delta_mrad"] == b["tests"][0]["delta_mrad"]
                    and a["frames"] == b["frames"]
                    and a["row"]["result"] == b["row"]["result"],
                    "different_test",
                )
            differences["pairs"] += 1
            differences["authored_only_test"] += bool(b["tests"]) and not a["tests"]
            differences["fitted_only_test"] += bool(a["tests"]) and not b["tests"]
            differences["authored_only_success"] += (
                a["row"]["result"] != "success" and b["row"]["result"] == "success"
            )
            differences["fitted_only_success"] += (
                b["row"]["result"] != "success" and a["row"]["result"] == "success"
            )
    return dict(differences)


def audit(path):
    store = Archive(path / "objects")
    rows = [parse(line) for line in (path / "rows.jsonl").read_bytes().splitlines()]
    require(len({r["pin"] for r in rows}) == len(rows), "duplicate_pin")
    groups = defaultdict(list)

    def check(row, tag, scene, learned=None):
        require(row["name"] == study.identity(tag, scene), "wrong_cohort")
        record = replay.verify(store, row, scene, learned)
        item = metrics(store, row, record)
        if tag in ("normal", "reversed", "load1", "load2") and scene.method == "confirm":
            item["post_pose"] = feedback.pose(store.read(item["frames"][1]))
        groups[study.group(tag, scene)].append(item)

    n = len(study.TEACHING)
    for row, seed in zip(rows[:n], study.TEACHING, strict=True):
        check(row, "teach", Scene(seed, "reversed"))
    learned = study.practice(rows[:n], store)
    ids = parse((path / "candidates.json").read_bytes())
    require(
        ids.keys() == learned.keys()
        and all(store.read(ids[k]) == v for k, v in learned.items()),
        "wrong_candidate",
    )
    for i, (row, (tag, scene)) in enumerate(zip(rows[n:], study.evaluation(), strict=True), 1):
        require(scene.seed not in study.TEACHING, "reused_training_seed")
        check(row, tag, scene, study.select(learned, tag, scene))
        if i % 100 == 0:
            print(f"Replayed {n + i}/{len(rows)}", file=sys.stderr)
    frozen = parse(learned["memory"])
    lucky = [
        x["row"]["scene"]["seed"]
        for x in groups["history.visual"]
        if x["row"]["result"] == "success" and x["row"]["contradictions"]
    ]
    summary = {k: summarize(v) for k, v in groups.items()}
    return dict(
        total=len(rows),
        support=len(frozen["support"]),
        bounds=frozen["bounds"],
        writes=sum(g["writes"] for g in summary.values()),
        frames=sum(g["frames"] for g in summary.values()),
        comparisons=sum(x["counts"]["compare"] for v in groups.values() for x in v),
        historical_pass_despite_conflict=lucky,
        paired_with_reversed=compare(groups),
        paired_diagnostics=paired_tests(groups),
        paired_eligibility=compare_eligibility(groups),
        groups=summary,
    )


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory", type=Path)
    cli.add_argument("--compare", type=Path)
    args = cli.parse_args()
    summary = audit(args.directory)
    print(json.dumps(summary, sort_keys=True, indent=2))
    print(
        "Evidence index", digest((args.directory / "rows.jsonl").read_bytes()), file=sys.stderr
    )
    if args.compare:
        require(
            canonical(summary) == canonical(parse(args.compare.read_bytes())), "changed_results"
        )


if __name__ == "__main__":
    main()
