"""同工位继续练习，事后检验。方案在运行第 17 批前固定。

主试验已观察到第 16 批的残留。两批世界全部保留，使用现有末版的权重和
标定，在同一第二段按原版生成器和更新规则从第 17 批延续到第 64 批。
每批最多调整 4，继续 48 批相当于三次以最大步长走完 0 至 64 的机会，
并不承诺走满或同权。后续批数、原结果和试题不能进入学习。

在第 16 到 64 批每一批结束时，用原来的 64 道同题独立归零标定重测，
先核对第 16 批与原件逐题一致。按主试验的 VS−SS 和 VV−SV 方向，
在第 16、24、32、48、64 批报告同工位两支至少有一题行动不同的世界数、
补测净差、同题分歧数、同权世界数。记录从第 16 批起首次同权的批号，
未达者保留未知。检查一旦同权，在后续相同输入下是否再次出现不同权重、
标定或行动。末批刚同权者没有之后的检验机会。只检查这次有限延长。

从框架根目录给出主批、复测的原始目录及新输出目录。
python3 -B docs/validation/preference/continuation.py "$out/trial" "$out/audit/replication" "$out/continuation"
"""

import argparse
from collections import Counter, defaultdict
from contextlib import ExitStack
import csv
import hashlib
import json
from pathlib import Path

import trial

START, END = 16, 64
CHECKPOINTS = (16, 24, 32, 48, 64)
BRANCHES = ("SS", "SV", "VS", "VV")
PAIRS = ("VS-SS", "VV-SV")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def rows(path):
    with path.open(encoding="utf-8", newline="") as stream:
        yield from csv.DictReader(stream)


def continue_world(world, initial, write):
    states = {START: initial}
    for branch, state in initial.items():
        write["states"]((world, branch, START, *state))
    for batch in range(START + 1, END + 1):
        pairs = list(trial.paired_batch(world, 2, batch))
        for item, (s, v) in enumerate(pairs, 1):
            write["tickets"]((world, 2, batch, item, s.bias, *v))
        schedules = dict(zip(("S", "V"), zip(*pairs), strict=True))
        states[batch] = {}
        for branch in BRANCHES:
            key = (world, branch, batch)
            weight, estimate = states[batch - 1][branch]
            estimate, totals, kept, counts = trial.practice_batch(
                schedules[branch[-1]], weight, estimate, key, write["practice"]
            )
            states[batch][branch] = (kept, estimate)
            write["states"]((*key, kept, estimate))
            write["batches"]((*key, weight, *totals, kept, kept, *counts))
    return states


def test_panel(world, batch, states, probes, write):
    actions = {}
    for branch, (weight, _) in states.items():
        actions[branch] = []
        for item, job in enumerate(probes, 1):
            scan = trial.scan_first(weight, job.cost)
            _, residual, ticks = trial.place(job, 0, scan)
            write((world, branch, batch, item, weight, scan, residual, ticks))
            actions[branch].append(scan)
    return actions


def compare(world, states, probes, write, stats):
    first_equal = {}
    for batch, current in states.items():
        actions = test_panel(world, batch, current, probes, write["tests"])
        for pair in PAIRS:
            left, right = pair.split("-")
            equal = current[left][0] == current[right][0]
            disagreement = sum(x != y for x, y in zip(actions[left], actions[right], strict=True))
            net = sum(actions[left]) - sum(actions[right])
            result = stats[pair]
            if pair in first_equal:
                result["later_checks"] += 1
                if current[left] != current[right] or disagreement:
                    result["later_differences"] += 1
            elif equal:
                first_equal[pair] = batch
            if batch in CHECKPOINTS:
                result["checkpoints"][batch].update(
                    different_worlds=int(disagreement > 0), net_scans=net, disagree=disagreement,
                    equal_weights=int(equal), equal_estimates=int(current[left][1] == current[right][1])
                )
            write["pairs"]((world, pair, batch, int(equal), disagreement, net, first_equal.get(pair, "")))
    for pair in PAIRS:
        if pair in first_equal:
            stats[pair]["first_equal"][first_equal[pair]] += 1
        else:
            stats[pair]["unmerged"] += 1


def check_start(original, repeated):
    def baseline(path):
        for row in rows(path):
            if row["branch"] in BRANCHES and int(row["batch"]) == START:
                yield row

    checked = 0
    for a, b in zip(baseline(original), baseline(repeated), strict=True):
        if a != b:
            raise ValueError((a, b))
        checked += 1
    return checked


def extend(source, out, expected_first):
    inputs = json.loads((source / "summary.json").read_text(encoding="utf-8"))
    if (inputs["first"], inputs["worlds"]) != (expected_first, 96):
        raise ValueError(source)
    for filename, expected in inputs["sha256"].items():
        path = source / filename if filename.endswith(".csv") else Path(__file__).with_name(filename)
        if digest(path) != expected:
            raise ValueError(path)
    worlds = range(expected_first, expected_first + 96)
    initial = defaultdict(dict)
    for row in rows(source / "states.csv"):
        if row["branch"] in BRANCHES and int(row["batch"]) == START:
            initial[int(row["world"])][row["branch"]] = (int(row["weight"]), int(row["estimate"]))
    stats = {
        pair: dict(checkpoints=defaultdict(Counter), first_equal=Counter(),
                   unmerged=0, later_checks=0, later_differences=0)
        for pair in PAIRS
    }
    out.mkdir()
    names = ("tickets", "practice", "batches", "states", "tests", "pairs")
    headers = trial.HEADERS | {"pairs": "world,pair,batch,equal_weights,disagree,net_scans,first_equal"}
    with ExitStack() as files:
        write = {}
        for name in names:
            stream = files.enter_context((out / f"{name}.csv").open("w", encoding="utf-8", newline=""))
            write[name] = csv.writer(stream, lineterminator="\n").writerow
            write[name](headers[name].split(","))
        states = {w: continue_world(w, initial[w], write) for w in worlds}
        probes = defaultdict(list)
        for row in rows(source / "probes.csv"):
            probes[int(row["world"])].append(trial.Ticket(*(int(row[k]) for k in trial.Ticket._fields)))
        for world in worlds:
            compare(world, states[world], probes[world], write, stats)

    checked = check_start(source / "tests.csv", out / "tests.csv")
    assert checked == 96 * 4 * 64
    files = {f"{name}.csv": digest(out / f"{name}.csv") for name in names}
    return dict(first=expected_first, worlds=96, start_checks=checked, pairs=stats,
                input_summary_sha256=digest(source / "summary.json"), sha256=files)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("primary", type=Path)
    parser.add_argument("replication", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    args.out.mkdir()
    summary = dict(continuation_sha256=digest(Path(__file__)),
                   primary=extend(args.primary, args.out / "primary", 814000),
                   replication=extend(args.replication, args.out / "replication", 48157021))
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n",
                                           encoding="utf-8")
