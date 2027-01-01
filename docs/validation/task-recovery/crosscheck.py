"""Compare Recovery 1 projections using the independent Python and Rust readers."""
import argparse
from collections import Counter
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

sys.dont_write_bytecode = True
from audit import digest, read_lines

ROOT = Path(__file__).resolve().parents[3]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("projection", type=Path)
    parser.add_argument("--rust", type=Path, default=ROOT / "target/release/weftlark-recovery")
    parser.add_argument("--python", type=Path, default=ROOT / "protocol/checks/test_recovery.py")
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    manifest = json.loads((args.projection / "manifest.json").read_text())
    if digest(args.projection / "packets.jsonl") != manifest["packets_sha256"]:
        raise SystemExit("packet digest mismatch")
    spec = importlib.util.spec_from_file_location("recovery_reference", args.python)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    rows = read_lines(args.projection / "packets.jsonl")
    payload = "".join(json.dumps(row["packet"], separators=(",", ":")) + "\n" for row in rows)
    rust = subprocess.run([str(args.rust.resolve())], input=payload, text=True,
                          capture_output=True, check=True)
    answers = [json.loads(line) for line in rust.stdout.splitlines()]
    if len(answers) != len(rows):
        raise SystemExit(f"Rust returned {len(answers)} rows for {len(rows)} packets")
    counts, examples, mismatches = Counter(), {}, []
    with (args.projection / "crosscheck.jsonl").open("w") as f:
        for row, rust_answer in zip(rows, answers):
            python_answer = module.review(row["packet"])
            key = row["mode"] + "/" + python_answer["next"] + "/" + python_answer["reason"]
            counts[key] += 1
            examples.setdefault(key, {"case": row["case"], "kind": row["kind"]})
            if rust_answer != python_answer:
                mismatches.append({"case": row["case"], "mode": row["mode"], "kind": row["kind"]})
            f.write(json.dumps({"case": row["case"], "mode": row["mode"], "kind": row["kind"],
                                "python": python_answer, "rust": rust_answer},
                               separators=(",", ":")) + "\n")
    report = {"packets_sha256": manifest["packets_sha256"], "n": len(rows),
              "counts": dict(sorted(counts.items())), "examples": examples,
              "mismatches": mismatches,
              "scope": "Source projections and explicitly simulated test-permit branches are separate."}
    args.report.write_text(json.dumps(report, indent=2) + "\n")
    if mismatches:
        raise SystemExit("reader mismatch")


if __name__ == "__main__":
    main()
