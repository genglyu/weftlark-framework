"""Independent frozen-policy supplements to an existing discovery reference."""

import argparse
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "recovery-discovery"))
import lab
import lab_score


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--reference", type=Path, required=True)
    p.add_argument("--policy", nargs=3, action="append", required=True, metavar=("NAME", "PATH", "SHA256"))
    p.add_argument("--run", action="store_true")
    a = p.parse_args()
    if not a.run:
        p.error("--run required")
    specs = {}
    for name, path, digest in a.policy:
        if name in specs:
            p.error("duplicate policy name")
        specs[name] = (Path(path), digest)
    # Validate all locks before starting any supplement.
    for path, digest in specs.values():
        if lab.sha(path) != digest:
            raise ValueError("policy digest mismatch")
    results = {}
    for name, (path, digest) in specs.items():
        results[name] = str(lab_score.score_supplement(a.reference, path, digest, name=name))
    print(json.dumps(results))


if __name__ == "__main__":
    main()
