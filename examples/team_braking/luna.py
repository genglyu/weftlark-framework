"""Score the supplied Luna answers against the stated frozen holdout cases."""
import argparse
import csv
import gzip
import json
import math
from decimal import Decimal
from pathlib import Path

from .policy import compile_policy


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--export-inputs", type=Path, help="Write input triples only, for a new timed turn")
    parser.add_argument("--answers", type=Path,
                        default=Path("docs/validation/team-braking/luna.json"))
    args = parser.parse_args()
    doc = json.loads(args.answers.read_text())
    if doc["inputs"] != "matched/shared R96, i=0..31, seed=41000+i, car=i%4, surface=i//4, case=i%8, rounded to six decimals":
        raise ValueError("Unrecognized case mapping")
    wanted = {(41000 + i, i % 4, i // 4, i % 8): i for i in range(32)}
    hats = {}
    with gzip.open(args.data / "snapshots.jsonl.gz", "rt") as f:
        for line in f:
            row = json.loads(line)
            if (row["world"], row["arm"], row["round"]) == ("matched", "shared", 96):
                hats[row["seed"]] = row["estimates"]
    cases = {}
    with gzip.open(args.data / "holdout.csv.gz", "rt", newline="") as f:
        for row in csv.DictReader(f):
            if row["world"] != "matched":
                continue
            key = tuple(int(row[x]) for x in ("seed", "car", "surface", "case"))
            if key in wanted:
                if key in cases:
                    raise ValueError(f"Duplicate case {key}")
                cases[key] = row
    answers = {k: doc[k] for k in ("no_tools", "python_allowed")}
    turns = doc["timed_direct"]
    for n, turn in enumerate(turns, 1):
        answers[f"turn{n}"] = turn["reply"]
    if len(cases) != 32 or any(len(xs) != 32 for xs in (doc["rows"], *answers.values())):
        raise ValueError("Missing cases or input rows")
    counts = {name: {"optimal": 0, "physical_pass": 0, "invalid": 0, "errors": []}
              for name in ("oracle", "compiled", *answers)}
    local_actions = []
    mismatches = []
    misses = []
    for key, i in wanted.items():
        seed, car, surface, case = key
        row = cases[key]
        actual = [hats[seed][car][surface], float(row["g"]), float(row["target"])]
        supplied = doc["rows"][i]
        if len(supplied) != 3 or [round(x, 6) for x in actual] != supplied:
            mismatches.append({"i": i, "supplied": supplied, "expected": [round(x, 6) for x in actual]})
            continue
        k, g, t = (Decimal(str(x)) for x in supplied)
        oracle = min(range(25, 251), key=lambda u: abs(k * (g * u / 100) ** 2 - t))
        local = compile_policy(*supplied[:2])(supplied[2])
        local_actions.append(local)
        actions = {name: xs[i] for name, xs in answers.items()}
        for name, u in {"oracle": oracle, "compiled": local, **actions}.items():
            c = counts[name]
            if type(u) is not int or not 25 <= u <= 250:
                c["invalid"] += 1
                c["errors"].append({"i": i, "action": u, "optimal": oracle})
                continue
            c["optimal"] += u == oracle
            if u != oracle:
                c["errors"].append({"i": i, "action": u, "optimal": oracle})
            target = float(row["target"])
            distance = float(row["k"]) * (float(row["g"]) * u / 100) ** 2
            distance *= math.exp(float(row["epsilon"]))
            success = abs(distance - target) <= .05 * target
            c["physical_pass"] += success
            if not success and name == "oracle":
                misses.append(dict(seed=seed, car=car, surface=surface, case=case, u=u,
                                   target=target, predicted=float(k * (g * u / 100) ** 2),
                                   actual=distance, error_fraction=(distance - target) / target))
    print(json.dumps({"n": 32, "input_mismatches": mismatches, "scores": counts, "oracle_misses": misses},
                     indent=2, ensure_ascii=False))
    if mismatches:
        raise SystemExit("Input metadata does not match archive")
    for turn in turns:
        if (turn["n"] != len(local_actions)
                or turn["local_matches"] != sum(a == b for a, b in zip(turn["reply"], local_actions))):
            raise ValueError("Timed reply disagrees with archived local action comparison")
    if args.export_inputs:
        args.export_inputs.write_text(json.dumps(doc["rows"]) + "\n")


if __name__ == "__main__":
    main()
