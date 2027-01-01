"""Independent retention replay for four previously unscored recovery groups."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from examples.transfer_lab import recovery_bench as bench
from examples.transfer_lab import revision_bench as revision

AUTHOR_SHA = "d088cd2fb520ccde1370d1d0b7f8aa0fd0d43886ddef9e57b2a2f2e8e801593b"
GROUPS = ("original.clean", "original.changed", "fresh.changed", "fresh.negative")


def run(episodes, out, candidate):
    raw = episodes.read_bytes()
    if hashlib.sha256(raw).hexdigest() != bench.FROZEN_SHA:
        raise ValueError("frozen episode digest mismatch")
    author = bench.load_recovery(candidate, AUTHOR_SHA)
    records = {g: [] for g in GROUPS}
    for line in raw.splitlines():
        row = json.loads(line)
        if row["group"] in records:
            records[row["group"]].append(row)
    if any(len(rows) != 36 for rows in records.values()):
        raise ValueError("expected 36 records per group")
    out.mkdir(parents=True, exist_ok=False)
    summary = {}
    with (out / "episodes.jsonl").open("x") as stream:
        for group, records_for_group in records.items():
            counts = Counter()
            for row in records_for_group:
                name, base = row["robot"], row["base"]
                base_fit = [r[:4] for r in row["base_fit"]]
                base_witness = [r[:4] for r in row["base_witness"]]
                take = bench.probe_measure(name, group, True, "probe")
                extra, _ = bench.advance(author, base, [], 20, take)
                params = bench.fit_revision(author, base, extra) if base is not None else None
                points = []
                if params is not None:
                    proposed = author["witness"](bench.clone(params))
                    if not isinstance(proposed, (list, tuple)) or len(proposed) != 2:
                        raise ValueError("expected two witness commands")
                    points = [bench.command_pair(q) for q in proposed]
                    forbidden = {tuple(r[:2]) for r in base_fit + base_witness + extra}
                    if (None in points or len({tuple(q) for q in points}) != 2
                            or any(tuple(q) in forbidden for q in points)):
                        raise ValueError("witness must be distinct and unused")
                wp = [bench.predict_revision(author, params, q) for q in points]
                op = [bench.predict_revision(author, params, r[:2]) for r in base_witness]
                take_witness = bench.probe_measure(name, group, True, "witness")
                witness = bench.sample_many(points, lambda q, n: take_witness(q, []))
                gate = bench.combined_gate(bench.witness_check(wp, witness),
                                           bench.witness_check(op, base_witness))
                truth = lambda cmd: revision.physical(
                    __import__("examples.transfer_lab.bench", fromlist=["machine"]).machine(name),
                    *cmd, group.split(".")[1])
                entries = []
                for prior in row["targets"]:
                    target = prior["target"]
                    v1, v2 = prior["old"], prior["new"]
                    v3 = bench.decide(author, params, gate, target, truth)
                    old22 = group == "original.changed" and v1["outcome"] == "failure"
                    retained = v2["outcome"] == "success" and v3["outcome"] == "success"
                    lost = v2["outcome"] == "success" and v3["outcome"] != "success"
                    paired = {}
                    for label, old in (("v1", v1), ("v2", v2)):
                        paired[label + "_recovered"] = old["outcome"] != "success" and v3["outcome"] == "success"
                        paired[label + "_regressed"] = old["outcome"] == "success" and v3["outcome"] != "success"
                    entries.append(dict(target=target, v1=v1, v2=v2, v3=v3, paired=paired,
                                        original_22=old22, v2_success_retained=retained, v2_success_lost=lost))
                    counts["targets"] += 1
                    counts["v3_" + v3["outcome"]] += 1
                    counts["v3_unissued"] += v3["command"] is None
                    counts["v3_issued_failure"] += v3["outcome"] == "failure"
                    counts["v2_success_retained"] += retained
                    counts["v2_success_lost"] += lost
                    if old22:
                        counts["original22_" + v3["outcome"]] += 1
                    for key, value in paired.items():
                        counts[key] += value
                counts["machines"] += 1
                counts["v3_probe_reads"] += len(extra)
                counts["v3_witness_reads"] += len(witness)
                counts["machines_with_v2_loss"] += any(t["v2_success_lost"] for t in entries)
                stream.write(json.dumps(dict(group=group, robot=name, base=base, base_fit=base_fit,
                    base_witness=base_witness, prior=row["extra_fit"], rows=extra, params=params,
                    witness=witness, wp=wp, op=op, gate=gate, prior_gate=row["new_gate"],
                    targets=entries), separators=(",", ":")) + "\n")
            summary[group] = dict(counts)
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    (out / "candidate-sha256.txt").write_text(AUTHOR_SHA + "\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--episodes", type=Path, required=True)
    p.add_argument("--candidate", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    root = (ROOT / "build").resolve()
    out = args.out.resolve()
    if root not in out.parents or out.exists():
        p.error("--out must be a new directory under build")
    run(args.episodes, out, args.candidate)
