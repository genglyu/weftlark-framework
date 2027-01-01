"""Generate the supplemental four-pad study from the frozen wrist study."""
import argparse
from pathlib import Path

FILES = ("author/policy.py", "public/BRIEF.md", "public/demo.npz", "sim/sim.py",
         "eval/design.py", "eval/run.py", "eval/report.py", "eval/test_eval.py", "eval/workers.py")
TOOLS = (
    ('"bottom", 1, 35, 0, 13, 7, 4, 0', '"bottom", 1, 35, 0, 13, 7, 4, 0, True'),
    ('"top", -2, 29, 1, 15, 6, 4, 4', '"top", -2, 29, 1, 15, 6, 4, 4, True'),
    ('"left", 0, 25, -4, 15, 6, 3, 4', '"left", 0, 25, -4, 15, 6, 3, 4, True'),
    ('"radial", 0, 32, 0, 12, 6, 3, 0', '"bottom", -1, 30, 2, 11, 6, 3, 4, True'),
)
SEEDS = (104729, 130363, 155921, 181081, 206369)


def replace(data, before, after):
    if data.count(before.encode()) != 1:
        raise ValueError(f"expected a single frozen line {before!r}")
    return data.replace(before.encode(), after.encode())


def prepare(source, output):
    if any((output / d).exists() for d in ("author", "eval", "public", "sim")):
        raise FileExistsError("choose a new destination without experiment sources")
    files = {k: (source / k).read_bytes() for k in FILES}
    for i, (old, new) in enumerate(TOOLS, 4):
        files["sim/sim.py"] = replace(files["sim/sim.py"], f"    {i}: Tool({old}),\n",
                                      f"    {i}: Tool({new}),\n")
    shifted = tuple(seed + 1_000_000 for seed in SEEDS)
    files["eval/design.py"] = replace(files["eval/design.py"], f"SEEDS = {SEEDS}\n",
                                      f"SEEDS = {shifted}\n")
    for key, data in files.items():
        dest = output / key
        dest.parent.mkdir(exist_ok=True, parents=True)
        with dest.open("xb") as out:
            out.write(data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    prepare(args.source, args.output)
