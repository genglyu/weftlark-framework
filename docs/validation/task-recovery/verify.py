"""Compare fresh simulations with the archived deterministic evidence."""
import json
from pathlib import Path
import sys

ARCHIVE = Path(__file__).resolve().parent


def load(path):
    return json.loads(path.read_text())


def comparable(value):
    if isinstance(value, list):
        return [comparable(x) for x in value]
    if not isinstance(value, dict):
        return value
    # Raw run digests include decision wall time. The audit has already
    # validated each fresh digest against its own manifest.
    ignored = {"decision_ns", "runs_sha256", "source_manifest_sha256"}
    return {k: comparable(v) for k, v in value.items() if k not in ignored}


def main(folder):
    for name in ("first", "20261231", "20270119", "20270302"):
        audit = load(folder / (name + ".json"))
        expected = 816 if name == "first" else 1312
        if (audit["case_count"] != 168 or audit["run_count"] != expected
                or audit["case_issues"] or audit["run_issues"]):
            raise SystemExit(f"independent audit failed for {name}")

    for name in ("audit", "seed_summary", "limits", "field_compare", "field_audit",
                 "projection", "gated"):
        result = load(folder / (("20270302" if name == "audit" else name) + ".json"))
        expected = load(ARCHIVE / (name + ".json"))
        for record in (result, expected):
            if name == "gated":
                record.pop("records")  # fresh directory
            if name == "field_audit":
                record["inputs_sha256"] = {Path(k).name: v for k, v in record["inputs_sha256"].items()}
        if comparable(result) != comparable(expected):
            raise SystemExit(f"outcome differs from archive: {name}")
        print(f"{name} agrees")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
