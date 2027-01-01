"""Compare retained practice histories with the protocol and the Rust reader."""

import argparse
from collections import Counter
from itertools import product
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "protocol"))
import conformance
from checks import test_achievement

ARMS = ("round_robin", "immediate", "receipt", "achievement", "silent", "shadow")


def grades(panel):
    if type(panel) is not str or len(panel) != 16 or set(panel) - {"P", "F"}:
        raise ValueError("invalid practice panel")
    return ["pass" if value == "P" else "fail" for value in panel]


def improves(before, after):
    return before != after and all(b == "fail" or a == "pass" for b, a in zip(before, after))


def history(records, key):
    rounds, credits = [], []
    current = None
    for step in range(1, 19):
        raw = next(records, None)
        if raw is None:
            raise ValueError(("incomplete practice history", key, step))
        row = conformance.load(raw)
        if (type(row["world"]) is not int or type(row["step"]) is not int
                or (row["world"], row["station"], row["arm"], row["step"]) != (*key, step)):
            raise ValueError(("unexpected practice order", key, step))
        before, after = grades(row["fixed_before"]), grades(row["fixed_after"])
        if step == 1:
            initial = current = before
        if before != current:
            raise ValueError(("wrong predecessor", key, step))
        fresh = improves(grades(row["fresh_before"]), grades(row["fresh_after"]))
        kept = row["adopted"]
        if kept is not (fresh and improves(before, after)):
            raise ValueError(("wrong retention", key, step))
        rounds.append(dict(candidate=after, check="pass" if fresh else "fail", kept=kept))
        if kept:
            current = after
        credits.append(row["credit"])

    request = conformance.dump(dict(initial=initial, rounds=rounds))
    report = test_achievement.evaluate(request)
    expected = [item["credit"] for item in report["rounds"]]
    if report["current"] != current or conformance.dump(expected) != conformance.dump(credits):
        raise ValueError(("wrong practice result", key))
    return request, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("reader", type=Path)
    args = parser.parse_args()
    meta = conformance.load((args.archive / "summary.json").read_text())
    if type(meta["first"]) is not int or type(meta["count"]) is not int or meta["count"] < 1:
        raise ValueError("invalid world range")
    worlds = range(meta["first"], meta["first"] + meta["count"])
    requests, reports, totals = [], [], Counter()
    with (args.archive / "practice.jsonl").open() as records:
        for key in product(worlds, "ABC", ARMS):
            request, report = history(records, key)
            requests.append(request)
            reports.append(report)
            for step in report["rounds"]:
                totals.update(step)
                totals["rounds"] += 1
        if next(records, None) is not None:
            raise ValueError("excess practice data")
    conformance.check([str(args.reader.resolve()), "--achievement"], requests, reports,
                      timeout=30, offline=True)
    print(conformance.dump(dict(histories=len(reports), **totals)))


if __name__ == "__main__":
    main()
