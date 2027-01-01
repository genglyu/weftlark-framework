"""Paired logical counterfactual on frozen regular candidate records only."""
import argparse
from collections import Counter
import json
from pathlib import Path

TOL = 4


def in_region(command):
    return command is not None and all(15 <= v <= 45 for v in command)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path, help="frozen results directory")
    args = parser.parse_args()
    totals = Counter()
    machines = []
    seen = set()
    with (args.results / "episodes.jsonl").open(encoding="utf-8") as f:
        for line in f:
            row = json.loads(line)
            if row["kind"] != "regular":
                continue
            robot = row["robot"]
            if robot in seen:
                raise ValueError("duplicate robot")
            seen.add(robot)
            fit_hits = sum(in_region(r[:2]) for r in row["fit"])
            witness_hits = sum(in_region(r[:2]) for r in row["witness"])
            if fit_hits or witness_hits:
                raise ValueError("perturbation changes recorded probe or witness")
            counts = Counter()
            for item in row["results"]["candidate"]:
                command = item["command"]
                target = item["target"]
                if command is None:
                    counts["no_command"] += 1
                    continue
                position = item["position"]
                old_error = max(abs(a - b) for a, b in zip(position, target))
                old = old_error <= TOL
                if item["outcome"] != ("success" if old else "false_accept"):
                    raise ValueError("inconsistent frozen outcome")
                hit = in_region(command)
                altered = [position[0] + (12 if hit else 0), position[1]]
                new_error = max(abs(a - b) for a, b in zip(altered, target))
                new = new_error <= TOL
                counts["inside" if hit else "outside"] += 1
                counts[("success" if old else "failure") + "_to_" +
                       ("success" if new else "failure")] += 1
            totals.update(counts)
            machines.append(dict(robot=robot, **counts))
    if len(machines) != 36:
        raise ValueError("expected 36 regular machines")
    report = dict(
        scope="logical paired counterfactual; not a new blind trial",
        rule="add 12 to x only when both command axes are in [15,45]",
        tolerance_per_axis=TOL,
        machines=len(machines),
        targets=sum(totals[k] for k in ("inside", "outside", "no_command")),
        probe_or_witness_changed=0,
        machines_with_affected_commands=sum(m.get("inside", 0) > 0 for m in machines),
        regressions=totals["success_to_failure"],
        machines_with_regressions=sum(m.get("success_to_failure", 0) > 0 for m in machines),
        target_classes=dict(totals),
        per_machine=machines,
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
