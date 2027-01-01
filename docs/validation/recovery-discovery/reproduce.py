"""Replay only the reviewed local policies, without a network or physical device."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lab
import lab_score
import report


def call(script, *args):
    return subprocess.check_output([sys.executable, "-IB", str(HERE / script), *args], text=True).strip()


def require_equal(a, b, name):
    if a != b:
        raise ValueError(f"unexpected {name}")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--reference", type=Path, default=HERE / "results.json")
    p.add_argument("--export", type=Path, help="save a fresh report to a new path")
    args = p.parse_args()
    pins = json.loads((HERE / "pins.json").read_text())
    for name, expected in pins["briefs"].items():
        require_equal(lab.sha(HERE / name), expected, name)

    main_policies = {}
    extra = {}
    for name, sha in pins["policies"].items():
        actor, version = name.split("_")
        path = HERE / actor / (version + ".py")
        require_equal(lab.sha(path), sha, name)
        (extra if actor == "lake" else main_policies)[name] = (path, sha)

    training = Path(call("lab.py", "--generate"))
    require_equal(lab.sha(training), pins["training"], "training set")
    practice = {"v3": report.training(training)}
    for name, expected in pins["feedback"].items():
        src, sha = (main_policies | extra)[name]
        output = training.parent / (name + ".json")
        call(
            "lab.py",
            "--private",
            training.parent / "private.json",
            "--policy",
            src,
            "--sha256",
            sha,
            "--output",
            output,
        )
        require_equal(lab.sha(output), expected, name + " practice feedback")
        practice[name] = report.training(output)

    command = ["--score", "--cohort-lock", HERE / "cohort-lock.json"]
    for name, (path, sha) in main_policies.items():
        command.extend(("--policy", name, path, sha))
    main_dir = Path(call("lab_score.py", *command))
    print("Main trial", main_dir)
    independent = json.loads(call("audit.py", main_dir))
    twin = json.loads(call("audit_twin.py", main_dir))
    require_equal(twin, json.loads((HERE / "twin.json").read_text()), "same-input counterexample")
    limit = json.loads(call("audit_limit.py", main_dir))
    require_equal(limit, json.loads((HERE / "limit.json").read_text()), "force limit intervention")
    summary = {
        "practice": practice,
        "main": report.summarize(main_dir, independent),
        "supplement": {},
    }
    lab.write(main_dir / "audit.json", independent)
    directories = {}
    for name, (path, sha) in extra.items():
        directory = lab_score.score_supplement(main_dir, path, sha)
        directories[name] = directory
        print(name, directory)
        audit = json.loads(call("audit.py", main_dir, directory))
        lab.write(directory / "audit.json", audit)
        summary["supplement"][name] = report.summarize(directory, audit, supplement=True)
    moves = json.loads(
        call("audit_moves.py", main_dir, directories["lake_round1"], directories["lake_round2"])
    )
    require_equal(report.digest(moves), pins["moves_sha256"], "intermediate observations")
    lab.write(main_dir / "moves.json", moves)
    if args.export:
        lab.write(args.export, summary)
    else:
        require_equal(summary, json.loads(args.reference.read_text()), "paired results")
        print("Practice inputs, paired outcomes, evidence, and record digests agree.")


if __name__ == "__main__":
    main()
