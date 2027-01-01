"""Regenerate the two paired cohorts, independent reviews and common-task curves."""

import argparse
import csv
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent


def run(program, *args, stdout=None):
    # continuation imports the adjacent trial module.
    flags = "-B" if program == "continuation" else "-IB"
    subprocess.run([sys.executable, flags, HERE / (program + ".py"), *args],
                   stdout=stdout, check=True)


def curves(name, folder, writer):
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    for branch in ("S", "V", "SS", "SV", "VS", "VV"):
        for batch in range(17):
            record = summary["profiles"][branch][str(batch)]
            writer.writerow((name, branch, batch, summary["worlds"], 64 * summary["worlds"],
                             record["weight"], record["scans"], record["passed"],
                             record["ticks"], record["score"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New directory for raw records and reports")
    out = parser.parse_args().output
    out.mkdir(parents=True)
    with (out / "curves.csv").open("x", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(("cohort", "branch", "batch", "worlds", "cases", "weight_sum",
                         "scans", "passed", "ticks", "score"))
        for name, first in (("primary", 814000), ("replication", 48157021)):
            folder = out / name
            run("trial", folder, "--first", str(first), "--count", "96")
            with (folder / "audit.json").open("x", encoding="utf-8") as report:
                run("audit", folder, stdout=report)
            run("transfer", folder / "states.csv", folder / "transfer")
            curves(name, folder, writer)
    run("continuation", out / "primary", out / "replication", out / "continuation")


if __name__ == "__main__":
    main()
