"""Run the public-API verification crate with pinned Kani and coverage checks."""

import argparse
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
HARNESSES = ("commit_window", "help_and_review", "barrier_and_regrant", "evidence_and_exit")


def run(*args):
    proc = subprocess.run(["cargo", "kani", *args], cwd=ROOT, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          env={**os.environ, "CARGO_NET_OFFLINE": "true"})
    print(proc.stdout, end="", flush=True)
    if proc.returncode:
        sys.exit(proc.returncode)
    return proc.stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", choices=HARNESSES, help="Check one harness")
    args = parser.parse_args()
    if "Kani Rust Verifier 0.69.0 (cargo plugin)" not in run("--version"):
        sys.exit("Expected Kani 0.69.0. See docs/verification.md")
    for harness in (args.only,) if args.only else HARNESSES:
        print(f"Running {harness}", flush=True)
        # Id uses a 32-byte comparison. Keep unwinding assertions enabled.
        output = run("--manifest-path", "tools/verification/Cargo.toml", "--lib",
                     "--output-format", "terse", "--exact", "--harness", f"proofs::{harness}",
                     "-Z", "unstable-options", "--cbmc-args", "--unwindset", "memcmp.0:33")
        if "VERIFICATION:- SUCCESSFUL" not in output or not re.search(
            r"\*\* 2 of 2 cover properties satisfied\b", output
        ):
            sys.exit(f"Missing proof or reachability witness for {harness}")


if __name__ == "__main__":
    main()
