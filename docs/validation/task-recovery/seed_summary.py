"""Aggregate independent audit reports, excluding public development examples."""
import argparse
from collections import Counter
import json
from pathlib import Path


def main():
    p = argparse.ArgumentParser()
    p.add_argument("audits", nargs="+", help="seed=path to audit JSON")
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    result = {}
    for item in a.audits:
        seed, path = item.split("=", 1)
        report = json.loads(Path(path).read_text())
        totals, pairs = {}, {}
        for key, row in report["groups"].items():
            group, kind = key.split("/")
            if group == "public":
                continue
            t = totals.setdefault(kind, Counter())
            for k, value in row.items():
                if type(value) is int:
                    t[k] += value
        for key, row in report["paired_v3"].items():
            group, kind = key.split("/")
            if group != "public":
                pairs.setdefault(kind, Counter()).update(row)
        result[seed] = {"source_manifest_sha256": report["source_manifest_sha256"],
                        "case_issues": len(report["case_issues"]),
                        "run_issues": len(report["run_issues"]),
                        "blind_totals": totals, "v3_paired": pairs}
    a.output.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
