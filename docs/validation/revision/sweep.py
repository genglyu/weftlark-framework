"""Paired full-domain check of frozen original-machine revisions. No fitting."""
import argparse
from collections import Counter
import hashlib
import json
from functools import lru_cache
from multiprocessing import get_context
from pathlib import Path

from examples.transfer_lab import bench, revision_bench as rev

NEW_SHA = "71edbf056aac5501784910578f72fb26a897031dc3515a9bd53f172eb2d2c74a"


def evaluate(fn, predict, params, gate, target, position):
    proposed = rev.pair(fn(params, *target)) if gate == "accept" else None
    pred = rev.prediction(predict, params, proposed)
    reason = None
    if gate != "accept":
        reason = gate
    elif proposed is None or pred is None:
        reason = "unknown"
    elif max(abs(a-b) for a, b in zip(pred, target)) > 4:
        reason = "prediction_error"
    sent = proposed if reason is None else None
    pos = position(*sent) if sent is not None else None
    error = max(abs(a-b) for a, b in zip(pos, target)) if pos is not None else None
    state = ("success" if error <= 4 else "failure") if error is not None else (
        "reject" if reason in ("reject", "prediction_error") else "unknown")
    return dict(proposed=proposed, command=sent, predicted=pred, position=pos,
                error=error, outcome=state, reason=reason)


def scan(row):
    group, name = row["group"], row["robot"]
    condition = group.split(".")[1]
    machine = bench.machine(name)

    @lru_cache(maxsize=None)
    def position(u, v):
        return rev.physical(machine, u, v, condition)

    def old_predict(p, u, v):
        return rev.predict(p, (u, v))

    methods = ((OLD["command"], old_predict, row["base"], row["old_gate"]),
               (NEW["command"], NEW["predict"], row["params"], row["new_gate"]))
    for entry in row["targets"]:
        for label, method in zip(("old", "new"), methods):
            got = evaluate(*method, entry["target"], position)
            if json.loads(json.dumps(got)) != entry[label]:
                raise ValueError(f"archived mismatch {group} {name} {entry['target']} {label}")
    stats, examples = Counter(), []
    for x in range(-55, 56):
        for y in range(-55, 56):
            target = (x, y)
            a = evaluate(*methods[0], target, position)
            b = evaluate(*methods[1], target, position)
            sa, sb = a["outcome"] == "success", b["outcome"] == "success"
            stats["targets"] += 1
            stats["old_success"] += sa
            stats["new_success"] += sb
            stats["regressed"] += sa and not sb
            stats["recovered"] += not sa and sb
            if sa and not sb and len(examples) < 3:
                examples.append(dict(robot=name, target=target, old=a, new=b))
    return group, stats, examples, len(row["targets"])


def main():
    global OLD, NEW
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    args = parser.parse_args()
    OLD = rev.load_old(Path("examples/transfer_lab/discovered.py"))
    NEW = rev.load_new(Path("examples/transfer_lab/revised.py"), NEW_SHA, OLD)
    records = [json.loads(line) for line in (args.results / "episodes.jsonl").read_text().splitlines()]
    rows = [r for r in records if r["group"] in ("original.clean", "original.changed")]
    if len(rows) != 72:
        raise ValueError("expected 72 frozen rows")
    totals, examples, affected = {}, {}, {}
    verified = 0
    with get_context("fork").Pool(4) as pool:
        for group, stats, cases, count in pool.imap(scan, rows):
            verified += count
            totals.setdefault(group, Counter()).update(stats)
            examples.setdefault(group, []).extend(cases[:max(0, 3-len(examples[group]))])
            machines = affected.setdefault(group, Counter())
            machines["machines"] += 1
            machines["regressed_machines"] += stats["regressed"] > 0
            machines["recovered_machines"] += stats["recovered"] > 0
    print(json.dumps(dict(input_sha256=hashlib.sha256((args.results/"episodes.jsonl").read_bytes()).hexdigest(),
                          old_sha256=rev.OLD_SHA, new_sha256=NEW_SHA,
                          archived_targets_verified=verified, totals=totals,
                          machines=affected, first_regressions=examples,
                          scope="Frozen original machines and gates, inclusive integer target square; includes previously tested targets."), indent=2))


if __name__ == "__main__":
    main()
