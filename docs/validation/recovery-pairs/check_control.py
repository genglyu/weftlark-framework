"""Score the informed 2 mm control separately from every blind policy."""

import argparse
import json
import sys
import tempfile
from collections import Counter
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "recovery-discovery")]
import audit
import compare_pairs
import lab
import lab_pairs
import lab_score

CONTROL = HERE / "control.py"
CONTROL_SHA = "b19d9e955ec1f6458148b75d9b2cebc5534e0ffcba835f32860d7ad7bd3ed3a7"
CASES_SHA = "99c3d7efa815e8718eb8b32aaa4357bb26eeda4a41fa8119fd64f9a5b56eb9a9"


def inspect_side(case, side):
    """Recheck strict outcomes and evidence available before each carry."""
    run = side["run"]
    result, metrics = run["result"], run["metrics"]
    for name, value in audit.outcome(case, run).items():
        if value != metrics[name]:
            raise ValueError("independent outcome mismatch " + name)
    # Both populations start before any prior transport. The pair generator
    # omits the empty historical sample list from the holdout records.
    if any(s["action"]["op"] == "carry" for s in case["world"]["prior"]):
        raise ValueError("unexpected inherited transport")
    checks, mid = audit.coverage({"baseline": [], **case}, result)
    steps = result["steps"]
    carries = [s for s in steps if s["action"]["op"] == "carry"]
    if len(checks) != len(carries) or len(carries) > 2:
        raise ValueError("segment count")
    first = carries[0] if carries else None
    if first and abs(first["action"]["x"] - first["before"]["x"]) != 2:
        raise ValueError("probe must start at the item and span 2 mm")
    readings = [
        s["result"]["value"]["mu_low"]
        for s in steps
        if s["result"].get("view") == "surface" and s["result"]["status"] == "ok"
    ]
    side.update(coverage=checks, read_between=mid, mu_low=readings)
    covered = bool(checks) and all(v == "pass" for v in checks)
    return dict(
        n=1,
        stopped_before_grasp=metrics["stopped"] and result["attempts"] == 0,
        first_attempted=bool(first),
        first_covered=checks[:1] == ["pass"],
        first_held=bool(first and first["after"]["held"] and first["after"]["lifted"]),
        first_loss=bool(first and first["result"]["status"] in compare_pairs.LOSSES),
        surface_compared=len(readings) == 2,
        surface_changed=len(readings) == 2 and readings[0] != readings[1],
        refer_held=bool(metrics["refer"] and metrics["held"]),
        second_attempted=len(checks) == 2,
        second_covered=checks[1:] == ["pass"],
        segments_uncovered=checks.count("uncovered"),
        segments_unknown=checks.count("unknown"),
        delivered_and_covered=metrics["strict"] and covered,
    )


def score_batch(bench, policy, batch, out):
    stats, records = compare_pairs.compare(bench, policy, batch)
    totals = {k: Counter(v) for k, v in stats["sides"].items()}
    with out.open("x") as stream:
        for pair, row in zip(batch, records, strict=True):
            if pair["source_id"] != row["source_id"]:
                raise ValueError("pair order")
            for side, counts in totals.items():
                case = pair["cases"][row[side + "_index"]]
                counts.update(inspect_side(case, row[side]))
            stream.write(json.dumps(row, separators=(",", ":"), allow_nan=False) + "\n")
    return dict(
        counts=stats["counts"],
        difference=stats["first_difference"],
        views=stats["differing_views"],
        benign=dict(totals["benign"]),
        hazard=dict(totals["hazard"]),
        sha256=lab.sha(out),
    )


def evaluate(bench, original, held_out, directory):
    """Use the same private pairs as reproduce.py, with separate output files."""
    if lab.sha(CONTROL) != CONTROL_SHA:
        raise ValueError("informed control digest mismatch")
    policy = bench.checked_policy(CONTROL)
    summary = dict(policy_sha256=CONTROL_SHA, twins={}, holdout={})
    for group, batches, seeds, size in (
        ("twins", original, lab_score.OLD_SEEDS, 71),
        ("holdout", held_out, lab_pairs.HOLDOUT_SEEDS, 32),
    ):
        if set(batches) != set(seeds):
            raise ValueError("control seeds")
        for seed, batch in batches.items():
            if len(batch) != size or len({p["source_id"] for p in batch}) != size:
                raise ValueError("control cohort")
            out = directory / f"control-{seed}.jsonl"
            summary[group][str(seed)] = score_batch(bench, policy, batch, out)
    return summary


def main():
    # The imported discovery tools also put their own reproduce.py on sys.path.
    sys.path.insert(0, str(HERE))
    from reproduce import challenge, reference

    build = lab.ROOT / "build"
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cases", type=Path, help="reuse the original cases.jsonl instead of regenerating it")
    args = p.parse_args()
    path = args.cases or reference() / "cases.jsonl"
    if lab.sha(path) != CASES_SHA:
        raise ValueError("reference cases digest mismatch")
    cases = {(r["seed"], r["id"]): r for r in audit.lines(path)}
    original = {seed: challenge(cases, seed) for seed in lab_score.OLD_SEEDS}
    bench, _ = lab.load()
    build.mkdir(exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="recovery_pairs_control_", dir=build))
    summary = evaluate(bench, original, lab_pairs.generate_holdouts(), out)
    lab.write(out / "summary.json", summary)
    print(out)


if __name__ == "__main__":
    main()
