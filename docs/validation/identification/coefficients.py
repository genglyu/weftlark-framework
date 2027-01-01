"""Post-hoc coefficient diagnostics on the frozen regular records only."""
import argparse
from fractions import Fraction
import json
from pathlib import Path
import runpy


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    args = parser.parse_args()
    audit = runpy.run_path(str(Path(__file__).resolve().with_name("audit.py")))
    machine = audit["machine"]
    keys = ("xu", "xv", "yu", "yv", "x0", "y0")
    errors = {key: [] for key in keys}
    vectors = set()
    names = set()
    signs = {"xv": 0, "yu": 0, "both": 0}
    with (args.results / "episodes.jsonl").open(encoding="utf-8") as f:
        for line in f:
            row = json.loads(line)
            if row["kind"] != "regular":
                continue
            name = row["robot"]
            if name in names:
                raise ValueError("duplicate robot")
            names.add(name)
            params = row["params"]
            if params is None:
                raise ValueError("missing regular parameters")
            a, b, c, d, e, f0 = machine(name)
            truth = dict(zip(keys, (Fraction(a, 100), Fraction(b, 100),
                                    Fraction(c, 100), Fraction(d, 100), e, f0)))
            estimated = {k: Fraction(params[k], 10000) for k in keys}
            vectors.add(tuple(estimated[k] for k in keys))
            for k in keys:
                errors[k].append(abs(estimated[k] - truth[k]))
            correct = {k: (estimated[k] > 0) == (truth[k] > 0) and estimated[k] != 0
                       for k in ("xv", "yu")}
            for k in correct:
                signs[k] += correct[k]
            signs["both"] += all(correct.values())
    if len(names) != 36:
        raise ValueError("expected 36 regular machines")
    report = {
        "scope": "post-hoc same-batch diagnostic; not for parameter selection",
        "machines": len(names),
        "distinct_six_parameter_vectors": len(vectors),
        "units": "gains and couplings in position/command; offsets in position units",
        "parameters": {k: {"mae": float(sum(v) / len(v)), "max_abs_error": float(max(v))}
                       for k, v in errors.items()},
        "max_gain_coupling_error": float(max(max(errors[k]) for k in keys[:4])),
        "max_offset_error": float(max(max(errors[k]) for k in keys[4:])),
        "correct_coupling_signs": signs,
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
