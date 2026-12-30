"""Audit repeated archives, compare all non-timing fields and emit compact tables."""

import argparse
import csv
import json
from collections import Counter
from math import ceil
from pathlib import Path
from statistics import median

from examples.catch import plan
from weftlark.capability import identity, resolve
from weftlark.lock import canonical, digest, require

from . import matrix
from .audit import Review, comparable


def distribution(values):
    ordered = sorted(values)
    return dict(
        median_ms=round(median(ordered) / 1e6, 4),
        p95_ms=round(ordered[ceil(0.95 * len(ordered)) - 1] / 1e6, 4),
    )


def timing(entries):
    result = {}
    for route in matrix.ROUTES:
        values = [entry["elapsed_ns"] for entry in entries if entry["route"] == route]
        result[route] = dict(
            n=len(values), **{k: distribution(v[k] for v in values) for k in values[0]}
        )
    return result


def trials(review):
    paired = []
    rows = review.data["rows"]
    for i, scene in enumerate(matrix.SCENES):
        group = [e for e in rows if e["row"]["scene"] == vars(scene)]
        row = next(e["row"] for e in group if e["route"] == "original")
        paired.append(
            dict(
                index=i,
                cohort="prior" if scene in plan.HOLDOUT else "additional",
                **vars(scene),
                comparisons=len(group) - 1,
                trigger_ns=row["trigger_ns"],
                writes=row["dispatches"],
                receipts=row["receipts"],
                requests=" ".join(row["requests"]),
                grade=row["grade"],
                held=row["truth"],
                false_release=row["false_release"],
                clearance_mm=row["clearance_mm"],
                trace=comparable(review.obj(row["evidence"])),
            )
        )
    return paired


def table(out, name, records):
    with (out / (name + ".csv")).open("x", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=records[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)


def path(result):
    plan = result["plan"]
    return " ".join(s["provider"] for s in plan["steps"]) if plan else ""


def summary(folders, out):
    batches = []
    for i, folder in enumerate(folders):
        review = Review(folder)
        counts = review.run()
        data = review.data
        duration = timing(data["rows"])
        batches.append(
            dict(raw_sha256=digest((folder / "study.json").read_bytes()), timing=duration)
        )
        untimed = identity(
            data
            | {
                "rows": [
                    {k: v for k, v in r.items() if k != "elapsed_ns"} for r in data["rows"]
                ]
            }
        )
        if i == 0:
            reference = untimed
        require(untimed == reference, "changed_non_timing_results")
    require(len(set(f.resolve() for f in folders)) == len(folders), "reused_batch")
    paired = trials(review)
    controls = data["controls"]
    admissions = [
        dict(
            case=name,
            decision=case["result"]["error"] or "resolved",
            reasons=" ".join(case["result"]["reasons"]),
            steps=path(case["result"]),
            writes=case["writes"],
        )
        for name, case in controls["admission"].items()
    ]
    dropped = [
        dict(
            phase=r["phase"],
            fault=r["fault"],
            at_ns=r["events"][-1]["now"],
            cause=r["cause"],
            dispatched=r["dispatched"],
            applied=len(r["writes"]),
            receipts=r["receipts"],
            uncertain=r["uncertain"],
            outcome=r["status"][-1],
            retry=r["retry"],
            remaining=path(r["advice"]),
        )
        for r in controls["drops"]
    ]
    masks = [
        dict(
            mask=k,
            changed_returns=m["changed"],
            writes=m["row"]["dispatches"],
            held=m["row"]["truth"],
            grade=m["row"]["grade"],
            requests=m["row"]["requests"],
        )
        for k, m in controls["masks"].items()
    ]
    registration = [
        dict(
            connected=r["active"], decision=r["refusal"] or "resolved", steps=path(r["result"])
        )
        for r in controls["registration"]
    ]
    report = dict(
        capability="1",
        protocol="0.2",
        behavior=matrix.RELEASE,
        python=data["python"],
        mujoco=data["mujoco"],
        seeds=data["seeds"],
        harness=data["harness"],
        per_batch=counts
        | dict(
            scenes=len(paired),
            comparisons=sum(p["comparisons"] for p in paired),
            routes=list(matrix.ROUTES),
            scene_outcomes=dict(Counter(p["grade"] for p in paired)),
            held=sum(p["held"] for p in paired),
            false_release=sum(p["false_release"] for p in paired),
            admissions=dict(Counter(r["decision"] for r in admissions)),
            registration=registration,
            docked={
                k: controls["docked"]["row"][k]
                for k in (
                    "run",
                    "trigger_ns",
                    "start_ns",
                    "dispatches",
                    "receipts",
                    "grade",
                    "truth",
                    "pin",
                )
            },
            withdrawals=len(dropped),
            unconfirmed=sum(r["uncertain"] for r in dropped),
            recovery=controls["recovery"]["row"]["grade"],
            masks=masks,
        ),
        paired_traces=identity(paired),
        excluding_elapsed_times=reference,
        batches=batches,
    )
    out.mkdir(parents=True, exist_ok=False)
    example = next(
        e for e in data["rows"] if e["route"] == "converted" and e["seed"] == matrix.SEEDS[0]
    )
    snapshot = review.obj(example["rechecked"])
    answer = resolve(snapshot)
    require(answer["plan_id"] == example["plan_id"], "example_mismatch")
    (out / "catalog.json").write_bytes(canonical(snapshot) + b"\n")
    (out / "answer.json").write_bytes(canonical(answer) + b"\n")
    for name, records in [
        ("paired", paired),
        ("admission", admissions),
        ("withdrawals", dropped),
    ]:
        table(out, name, records)
    (out / "summary.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(
        f"{len(batches)} audited batches, {len(paired)} scenes each, common records {reference}"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", nargs="+", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    summary(args.folders, args.out)
