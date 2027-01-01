#!/usr/bin/env python3
"""Enumerate PLAN.md. Only the environment and scorer receive the true point."""
import argparse
import csv
import json
import subprocess
from collections import Counter, defaultdict
from itertools import product
from pathlib import Path

POINTS = list(product(range(180, 421, 30), range(-120, 121, 20)))  # (z, x)
ACTIONS = [(x, z) for z in range(210, 391, 60) for x in range(-120, 121, 40)]
POLICIES = ("none", "other", "depth", "size", "task")
OUTCOMES = ("hit", "wrong", "excluded", "false_exclusion", "unknown", "conflict")
CORRECT = {"hit", "excluded"}


def column(x, z, cx=0, f=12):
    return (2 * f * (x - cx) + z) // (2 * z)


def sensor(view, d, point, bias=0):
    x, z = point
    cx = (120, -120)[view]
    if any(abs((cx - finger) * z + (x - cx) * 60) <= 6 * z for finger in (-d, d)):
        return 0  # explicit occlusion
    return 64 + column(x, z, cx, 24) if view == 0 else 1 + (z + bias) // 60


def groups(bounded):
    bins = defaultdict(list)
    for z, x in POINTS:
        for prior in ("all", str((z - 180) // 90)):
            bins[prior, column(x, z)].append((x, z))
    for R, d in product((300, 350, 400), (80, 100)):
        for (prior, col), points in bins.items():
            rows = [["pass" if a*a + b*b <= R*R and abs(x-a) <= 20 and abs(z-b) <= 30
                     else "fail" for a, b in ACTIONS] for x, z in points]
            views = [[[sensor(0, d, p)] for p in points], []]
            error = 30 if bounded else 0
            for point in points:
                lo, hi = (sensor(1, d, point, b) for b in (-error, error))
                views[1].append(list(range(lo, hi + 1)))
            packet = dict(complete=True, rows=rows, views=views, observed=None)
            yield dict(R=R, d=d, prior=prior, col=col, points=points, packet=packet)


def reference(packet):
    """Small comparison oracle for this complete pass/fail menu only."""
    rows, views, observed = (packet[k] for k in ("rows", "views", "observed"))
    masks = [{i for i, state in enumerate(row) if state == "pass"} for row in rows]

    def decide(indices):
        if not indices:
            return "conflict", None
        choices = [masks[i] for i in indices]
        common = set.intersection(*choices)
        if common:
            return "common", min(common)
        return ("unknown" if any(choices) else "excluded"), None

    remaining = list(range(len(rows)))
    if observed is not None:
        view, value = observed
        remaining = [i for i, values in enumerate(views[view]) if value in values]
    decision, action = decide(remaining)
    result = dict(decision=decision, action=action, remaining=len(remaining), view=None, worst=None)
    if observed is None and decision == "unknown":
        best = len(rows)
        for v, view in enumerate(views):
            parts = defaultdict(list)
            for i, values in enumerate(view):
                for value in values:
                    parts[value].append(i)
            worst = max((len(p) for p in parts.values() if decide(p)[0] == "unknown"), default=0)
            if worst < best:
                best = worst
                result.update(view=v, worst=best)
    return result


def solve(batch, solver, trace):
    replies = [reference(p) for p in batch.values()]
    if solver is not None:
        lines = "".join(json.dumps(p, separators=(",", ":")) + "\n" for p in batch.values())
        output = subprocess.run([solver], input=lines, text=True, check=True, stdout=subprocess.PIPE)
        actual = [json.loads(line) for line in output.stdout.splitlines()]
        for key, expected, got in zip(batch, replies, actual, strict=True):
            if expected != got:
                raise ValueError((key, expected, got))
        replies = actual
    for (group, view, value), answer in zip(batch, replies, strict=True):
        print(json.dumps(dict(group=group, view=view, value=value, answer=answer)), file=trace)
    return dict(zip(batch, replies, strict=True))


def select(packet, initial):
    if initial["decision"] != "unknown":
        return dict.fromkeys(POLICIES)
    sizes = [max(Counter(r[0] for r in view).values()) for view in packet["views"]]
    size = sizes.index(min(sizes)) if min(sizes) < len(packet["rows"]) else None
    return dict(none=None, other=0, depth=1, size=size, task=initial["view"])


def grade(answer, R, x, z):
    good = {i for i, (a, b) in enumerate(ACTIONS)
            if a-20 <= x <= a+20 and b-30 <= z <= b+30 and a**2 <= R**2 - b**2}
    if answer["decision"] == "common":
        return "hit" if answer["action"] in good else "wrong"
    if answer["decision"] == "excluded":
        return "false_exclusion" if good else "excluded"
    return answer["decision"]


def evaluate(out, solver, bounded=False):
    raw = out / "raw"
    raw.mkdir(parents=True, exist_ok=False)
    data = list(groups(bounded))
    with (raw / "groups.jsonl").open("w") as log:
        for g, group in enumerate(data):
            print(json.dumps(dict(group=g, **group)), file=log)
    calls = {(g, None, None): group["packet"] for g, group in enumerate(data)}
    cases, extra = [], {}
    with (raw / "answers.jsonl").open("w") as trace:
        answers = solve(calls, solver, trace)
        for g, group in enumerate(data):
            packet = group["packet"]
            initial = answers[g, None, None]
            choices = {"bounded": initial["view"]} if bounded else select(packet, initial)
            for (row, point), bias in product(enumerate(group["points"]), (0, 30)):
                keys = {}
                for policy, view in choices.items():
                    value = None if view is None else sensor(view, group["d"], point, bias)
                    key = (g, view, value)
                    if view is not None and key not in extra:
                        extra[key] = dict(packet, observed=[view, value])
                    keys[policy] = key
                cases.append((g, row, *point, bias, keys))
        answers.update(solve(extra, solver, trace))
    records = {}
    with (raw / "trials.csv").open("w", newline="") as log:
        writer = csv.writer(log)
        writer.writerow("group row x z bias policy view value remaining action outcome".split())
        for g, row, x, z, bias, keys in cases:
            for policy, key in keys.items():
                _, view, value = key
                answer = answers[key]
                outcome = grade(answer, data[g]["R"], x, z)
                writer.writerow([g, row, x, z, bias, policy, view, value, answer["remaining"],
                                 answer["action"], outcome])
                records[bias, g, row, policy] = view, outcome
    print(f"{len(data)} groups, {len(extra)} distinct follow-ups, {len(cases)} cases")
    return records


def summarize(out, records, baseline=None):
    totals = defaultdict(Counter)
    for (bias, g, row, policy), (view, outcome) in records.items():
        t = totals[bias, policy]
        t[outcome] += 1
        t[view] += 1
        if baseline is None:
            old, new = outcome, records[bias, g, row, "task"][1]
        else:
            old_view, old = baseline[bias, g, row, "task"]
            new = outcome
            t["to_other"] += old_view == 1 and view == 0
            t["to_depth"] += old_view == 0 and view == 1
            t["to_none"] += old_view is not None and view is None
        t["gain"] += new in CORRECT and old not in CORRECT
        t["loss"] += old in CORRECT and new not in CORRECT
    base = baseline is None
    columns = ("task_gain", "task_loss") if base else (
        "bounded_gain", "bounded_loss", "to_other", "to_depth", "to_none")
    with (out / "results.csv").open("w", newline="") as log:
        writer = csv.writer(log, lineterminator="\n")
        writer.writerow(["bias_mm", "policy", "n", "correct", *OUTCOMES,
                         "other_reads", "depth_reads", *columns])
        for bias, name in product((0, 30), POLICIES if base else ("bounded",)):
            t = totals[bias, name]
            n = sum(t[k] for k in OUTCOMES)
            assert n == 1404 == t[0] + t[1] + t[None]
            assert (base and bias) or not (t["wrong"] + t["false_exclusion"] + t["conflict"])
            writer.writerow([bias, name, n, t["hit"] + t["excluded"], *(t[k] for k in OUTCOMES),
                             t[0], t[1], t["gain"], t["loss"], *(t[k] for k in columns[2:])])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--solver", type=Path, help="path to self_model JSONL executable")
    mode.add_argument("--reference", action="store_true", help="Python dry run")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    solver = args.solver.resolve() if args.solver else None
    baseline = evaluate(args.out, solver)
    summarize(args.out, baseline)
    extra = args.out / "bounded"
    summarize(extra, evaluate(extra, solver, bounded=True), baseline)


if __name__ == "__main__":
    main()
