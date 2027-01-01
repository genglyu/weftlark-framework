"""Post-hoc limits diagnostic on frozen recovery and retention results."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from examples.transfer_lab import recovery_bench as bench

SHA = "d088cd2fb520ccde1370d1d0b7f8aa0fd0d43886ddef9e57b2a2f2e8e801593b"


def read_group(path, group):
    result = []
    with path.open() as f:
        for line in f:
            row = json.loads(line)
            if row["group"] == group:
                result.append(row)
    if len(result) != 36:
        raise ValueError("expected 36 machines")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--main", type=Path, required=True)
    parser.add_argument("--retention", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    args = parser.parse_args()
    predict = bench.load_recovery(args.candidate, SHA)["predict"]
    clean = read_group(args.retention / "episodes.jsonl", "original.clean")
    changed = read_group(args.retention / "episodes.jsonl", "original.changed")
    shifted = read_group(args.main / "episodes.jsonl", "replay.shifted")
    whole = []
    for row in clean:
        if all(t["v3"]["command"] is None for t in row["targets"]):
            whole.append(dict(robot=row["robot"], gate=row["gate"],
                              fit_present=row["params"] is not None,
                              reasons=dict(Counter(t["v3"]["reason"] for t in row["targets"]))))
    classes = Counter()
    for row in changed:
        for target in row["targets"]:
            v2, v3 = target["v2"], target["v3"]
            if v2["outcome"] != "success" or v3["command"] is not None:
                continue
            params, command = row["params"], v2["command"]
            if params is None or command is None:
                classes["no_model_or_command"] += 1
                continue
            pred = predict(bench.clone(params), *command)
            if pred is None:
                classes["boundary_unknown"] += 1
            elif max(abs(a - b) for a, b in zip(pred, target["target"])) > 4:
                classes["prediction_error"] += 1
            else:
                classes["other"] += 1
    bounds = Counter()
    for row in shifted:
        p = row["params"]
        if p is None or p["mode"] != 1:
            bounds["no_region"] += 1
            continue
        exact = [p[a] == p[b] for a, b in
                 (("ou", "lu"), ("hu", "pu"), ("ov", "lv"), ("hv", "pv"))]
        bounds["all_four_exact" if all(exact) else "narrowed_only"] += 1
        bounds["exact_" + str(sum(exact))] += 1
    print(json.dumps(dict(scope="post-hoc diagnostic on frozen results",
                          original_clean_whole_unissued=whole,
                          original_changed_v2_success_v3_unissued=dict(classes),
                          replay_shifted_boundaries=dict(bounds)), indent=2))


if __name__ == "__main__":
    main()
