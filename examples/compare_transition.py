"""Pair two audited cart studies by scenario, starting state and step, never by order."""

import argparse
from collections import Counter
from pathlib import Path

from weftlark.lock import digest, parse, require
from weftlark.sim.archive import save_json, table

from .check_transition import audit


def paired(root, out):
    out.mkdir(parents=True, exist_ok=False)
    groups, setups, summary, misses = [], [], [], []
    for engine in ("mujoco", "physx"):
        path = root / engine
        rows, coverage = audit(path)
        setup = parse((path / "setup.json").read_bytes())
        require(setup["simulator"]["engine"] == engine, "swapped study")
        groups.append({(r["step_ms"], r["start"], r["case"]): r for r in rows})
        misses.extend(m for result in coverage for m in result["misses"])
        setups.append(
            setup
            | dict(
                rows=len(rows),
                trials_sha256=digest((path / "trials.csv").read_bytes()),
                model_misses=sum(bool(c["misses"]) for c in coverage),
                max_position_residual_mm=max(c["worst"][0] for c in coverage),
                max_velocity_residual_mm_s=max(c["worst"][1] for c in coverage),
            )
        )
        for case in setup["cases"]:
            subset = [r for r in rows if r["case"] == case]
            outcomes = Counter(r["outcome"] for r in subset)
            summary.append(
                dict(
                    engine=engine,
                    case=case,
                    trials=len(subset),
                    success=outcomes["success"],
                    failure=outcomes["failure"],
                    unknown=outcomes["unknown"],
                    confirmed=sum(r["capture_ms"] is not None for r in subset),
                    physically_in_range=sum(
                        r["physical_capture_ms"] is not None for r in subset
                    ),
                    recovered=sum(r["recovery"] == "pass" for r in subset),
                    settled=sum(r["settled"] for r in subset),
                    closed=sum(r["phase"] == "closed" for r in subset),
                    max_post_mm=max(r["post_mm"] for r in subset),
                    max_absolute_mm=max(r["peak_mm"] for r in subset),
                )
            )
    a, b = groups
    require(
        a.keys() == b.keys()
        and all(
            setups[0][k] == setups[1][k]
            for k in ("starts", "steps", "runtime", "release", "cases")
        ),
        "incompatible studies",
    )
    keys = (
        "transition_ms",
        "capture_ms",
        "barrier_ms",
        "phase",
        "outcome",
        "recovery",
        "history",
        "reason",
    )
    counts = {name: sum(a[k][name] != b[k][name] for k in a) for name in keys}
    changes = [
        dict(
            step_ms=k[0],
            start=k[1],
            case=k[2],
            field=field,
            mujoco=a[k][field],
            physx=b[k][field],
        )
        for k in sorted(a)
        for field in keys
        if a[k][field] != b[k][field]
    ]
    save_json(
        out / "comparison.json",
        dict(
            pairs=len(a),
            disagreements=counts,
            changes=changes,
            numerical_model_pass=not misses,
            studies=setups,
        ),
    )
    (out / "summary.csv").write_text(table(summary))
    if misses:
        (out / "model-misses.csv").write_text(table(misses))
    print(f"{len(a)} pairs | differences {counts}")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("out", type=Path)
    args = p.parse_args()
    paired(args.root, args.out)
