"""Re-grade the paired paths and export a local CSV, using the standard library alone."""

import argparse
import csv
import hashlib
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

REFERENCE = Path(__file__).resolve().parents[3] / "docs/validation/codex/guard/results.json"
SLOTS = ("original", "separate", "motion", "projection", "a1", "b", "c")
COLUMNS = (
    "台架,记录号,表号,负载变化百分比,目标1微米,目标2微米,受力开始毫秒,受力轴,外力毫牛,"
    "读数扰动,方案,原动作首次违规毫秒,报警毫秒,报警类别,只求助,允许接管,复练,练习总场次,"
    "原表后续通过数,选定后续通过数,后续任务数"
).split(",")
LABELS = {"success": "通过", "failure": "失败", "unknown": "未知"}
REASONS = {
    "early": "提前",
    "late": "迟报",
    "miss": "漏报",
    "false_stop": "误中断",
    "quiet": "未报警且成功",
}


def check(valid, why):
    if not valid:
        raise ValueError(why)


def read(path):
    return json.loads(path.read_bytes())


def grade(truth, goal):
    check(len(truth) <= 20 and len(goal) == 2, "wrong dimensions")
    for n, (pos, speed) in enumerate(truth, 1):
        check(
            len(pos) == len(speed) == 2 and all(map(math.isfinite, pos + speed)),
            "invalid truth",
        )
        for k in range(2):
            if abs(pos[k]) > 32000 or (
                n >= 17 and (abs(pos[k] - goal[k]) > 300 or abs(speed[k]) > 4000)
            ):
                return "failure", n
    return ("success" if len(truth) == 20 else "unknown"), None


def verified_later(directory, sdk):
    folder = directory / "budget"
    plan = read(folder / "study.json")
    trials = read(folder / "extra.json")
    check(len(plan["goals"]) == 3 and len(plan["blocks"]) == 110, "wrong design")
    records = {}
    for index, key in enumerate(plan["blocks"]):
        prefix = f"budget.{sdk}.judge.{index}."
        stages = (prefix + "scan.", prefix + "practice.", prefix + "qualify.")
        cost = sum(part.startswith(stages) for part in trials)
        check(key[0] == sdk and cost == 7, "other practice")
        counts = []
        for arm in ("retained", "relearned"):
            successes = 0
            for k, target in enumerate(plan["goals"]):
                r = trials[f"{prefix}{arm}.{k}"]
                check(
                    r["scene"]["goal"] == target and r["scene"]["load"] == plan["loads"][index],
                    "unpaired goal",
                )
                evidence = (folder / "objects" / r["evidence"]).read_bytes()
                check(hashlib.sha256(evidence).hexdigest() == r["evidence"], "changed trace")
                truth = json.loads(evidence)["truth"]
                status, _ = grade(truth, target)
                check(status == r["result"] and status != "unknown", "unverified goal")
                successes += status == "success"
            counts.append(successes)
        records[tuple(key)] = (*counts, cost)
    return records


def family(case):
    if case["force"]:
        return "unseen" if case["force"][0] == 19 else "pulse"
    return "load" if case["sensor"] == "clean" else case["sensor"]


def classify(t, bad):
    if bad is None:
        return "false_stop" if t < 20 else "quiet"
    if t == 20:
        return "miss"
    return "early" if t < bad else "late"


def export_rows(root):
    report = read(REFERENCE)
    tally = defaultdict(Counter)
    for sdk in ("SharpaWave", "ShadowHand"):
        folder = root / sdk
        plans = read(folder / "design.json")["cases"]
        paths = read(folder / "first.json")
        tests = verified_later(folder, sdk)
        check(len(plans) == len(paths) == 630, "missing rows")
        for i, (case, path) in enumerate(zip(plans, paths, strict=True)):
            j = case["group"]
            shift = case["shift"]
            old, new, cost = tests[(sdk, j, shift)]
            target = case["goal"]
            force = case["force"]
            group = family(case)
            raw = path["reference"]["truth"]
            status, bad = grade(raw, target)
            check(status != "unknown", "incomplete original")
            for name in SLOTS:
                decision = path["exits"][name]
                t = decision["tick"]
                check(0 <= t <= 20, "bad exit")
                train = decision["practice"]
                tip = classify(t, bad)
                alone, _ = grade(raw[:t], target)
                used = path["recoveries"][str(t)]["truth"] if t < 20 else raw
                check(used[:t] == raw[:t], "mismatched handover")
                assisted, _ = grade(used, target)
                selected = new if train else old
                count = tally[group, name]
                count["n"] += 1
                count["base_success"] += bad is None
                count[tip] += 1
                count["unassisted_" + alone] += 1
                count["assisted_" + assisted] += 1
                count["gained"] += bad is not None and assisted == "success"
                count["lost"] += bad is None and assisted != "success"
                count["triggered"] += train
                count["cost"] += cost * train
                count["success"] += selected
                count["unneeded"] += old == 3 and train
                count["missed_blocks"] += old < 3 and not train
                yield (
                    sdk,
                    i,
                    j + 1,
                    shift,
                    *target,
                    *([50 * force[0], force[1] + 1, force[2]] if force else ["", "", ""]),
                    case["sensor"],
                    name,
                    50 * bad if bad else "",
                    50 * t if t < 20 else "",
                    REASONS[tip],
                    LABELS[alone],
                    LABELS[assisted],
                    "是" if train else "否",
                    cost * train,
                    old,
                    selected,
                    3,
                )
    check(len(tally) == 5 * len(SLOTS), "missing group")
    for (key, name), counts in tally.items():
        group = report["groups"][key]
        for section, fields in (
            (
                "current",
                (
                    "n",
                    "base_success",
                    "early",
                    "late",
                    "miss",
                    "false_stop",
                    "gained",
                    "lost",
                    "assisted_success",
                    "assisted_failure",
                    "assisted_unknown",
                    "unassisted_success",
                    "unassisted_failure",
                    "unassisted_unknown",
                ),
            ),
            ("later", ("triggered", "cost", "success", "unneeded", "missed_blocks")),
        ):
            for field in fields:
                check(counts[field] == group[section][name][field], f"{key}.{name}.{field}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("csv", nargs="?", type=Path, help="optional new CSV file")
    args = parser.parse_args()
    rows = list(export_rows(args.root))
    check(all(len(row) == len(COLUMNS) for row in rows), "column mismatch")
    if args.csv is not None:
        with args.csv.open("x", newline="", encoding="utf-8-sig") as out:
            writer = csv.writer(out)
            writer.writerow(COLUMNS)
            writer.writerows(rows)
    print(len(rows), "paired decisions verified")
