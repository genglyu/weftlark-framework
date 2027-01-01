"""Export local, offline views of the paired main run after report.py succeeds."""
import argparse
import base64
import hashlib
import json
from pathlib import Path

import numpy as np


def records(path, name):
    with (path / (name + ".jsonl")).open() as f:
        for line in f:
            yield json.loads(line)


def build(path):
    # The 128 images for each (seed, tool) were reused at every checkpoint.
    rows = [r for r in records(path, "by_group") if r["phase"] == "new" and r["seed"] is None]
    outcomes = {}
    for r in records(path, "tests"):
        if r["phase"] == "new":
            outcomes.setdefault(r["input"], {}).setdefault(str(r["seen"]), {})[r["arm"]] = r["pred"]
    cases = {}
    for row in records(path, "inputs"):
        if row["id"] not in outcomes:
            continue
        art = path / "artifacts" / (row["sha256"] + ".npz")
        if hashlib.sha256(art.read_bytes()).hexdigest() != row["sha256"]:
            raise ValueError(row["id"])
        with np.load(art, allow_pickle=False) as file:
            rgb, opening, label, kind = (file[key] for key in ("rgb", "opening", "label", "kind"))
        for n, group in outcomes[row["id"]].items():
            pred = np.array([group[a] for a in "ISF"])
            hit = np.where(label[:, 0] < 0, (pred == -1).all(2),
                           ((pred - label)**2).sum(2) <= 16)
            for i in np.flatnonzero(~hit.all(0)):
                key = f"{row['seed']}/{row['tool']}/{i}"
                if key not in cases:
                    cases[key] = dict(seed=row["seed"], tool=row["tool"], index=int(i),
                                      label=label[i].tolist(), kind=int(kind[i]),
                                      opening=float(opening[i]), checks={},
                                      rgb=base64.b64encode(rgb[i].tobytes()).decode())
                cases[key]["checks"][n] = [pred[:, i].tolist(), hit[:, i].tolist()]
    # Reconcile the complete gallery with the independently re-scored table.
    table = []
    for r in rows:
        n, tool = r["seen"], r["tool"]
        hits = [r["arms"][a]["all"]["correct"] for a in "ISF"]
        total = r["arms"]["I"]["all"]["n"]
        delta = r["pairs"]["S-I"]["all"]
        bad = [v["checks"][str(n)][1] for v in cases.values()
               if (tool is None or v["tool"] == tool) and str(n) in v["checks"]]
        if any(total - sum(not b[j] for b in bad) != hits[j] for j in range(3)):
            raise ValueError("inconsistent score")
        table.append([tool, n, total, *hits, delta["gained"], delta["lost"]])
    config = json.loads((path / "manifest.json").read_text())["plan"]
    return dict(rows=table, cases=list(cases.values()), multi=config["seeds"][0] == 1104729)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("main", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    payload = build(args.main)
    template = Path(__file__).with_name("review.html").read_text()
    args.output.write_text(template.replace("<!--RECORDS-->", json.dumps(payload, separators=(",", ":"))))
    print(f"{len(payload['cases'])} unique frames with one or more errors")
