"""Compare a new MuJoCo batch against the original C++ tables and optional raw records."""

import argparse
import csv
import gzip
import json
from pathlib import Path

REPORTS = Path(__file__).resolve().parents[1]


def table(folder, name):
    with (folder / f"{name}.csv").open(encoding="utf-8", newline="") as file:
        return [row for row in csv.DictReader(file) if row["engine"] == "mujoco"]


def record(folder, run):
    with gzip.open(folder / "records" / f"{run}.json.gz") as file:
        trial = json.load(file)
    # Check provenance before removing the independently issued run labels.
    if trial["setup"].pop("run") != run or trial["engine"] != "mujoco":
        raise ValueError(f"{run}: wrong trial")
    for packet, reply in trial["events"]:
        if packet.pop("run") != run or reply.pop("run") != run:
            raise ValueError(f"{run}: wrong event owner")
    return trial


def canonical(value):
    return json.dumps(value, allow_nan=False, sort_keys=True, separators=(",", ":"))


def compare_raw(old, new, legacy):
    if legacy:
        # The recovery study added two fields to the planner log. The original
        # four-model bank has no expansion. Confirm the equivalent values first.
        for decision in new["decisions"]:
            if decision.pop("expanded") is not False:
                raise ValueError("unexpected expansion")
            if decision.pop("initial_rmse_um") != decision["fit_rmse_um"]:
                raise ValueError("changed initial fit")
    if old.keys() != new.keys():
        raise ValueError("different record fields")
    for key in old:
        if canonical(old[key]) != canonical(new[key]):
            raise ValueError(f"different record field {key}")


def compare(folder, raw):
    meta = json.loads((folder / "manifest.json").read_text())
    if meta["engines"] != ["mujoco"] or not meta["complete"]:
        raise ValueError("expected a complete MuJoCo-only batch")
    reference = REPORTS / {"full": "rail", "recovery": "recovery"}[meta["matrix"]]
    baseline = json.loads((reference / "manifest.json").read_text())
    for key in ("matrix", "seeds", "steps_ns", "cases", "twin_mujoco", "binding"):
        if meta[key] != baseline[key]:
            raise ValueError(f"changed {key}")
    if raw and (raw / "trials.csv").read_bytes() != (reference / "trials.csv").read_bytes():
        raise ValueError("original raw batch and committed table differ")
    if table(reference, "summary") != table(folder, "summary"):
        raise ValueError("different summary")
    current = table(folder, "trials")
    expected = table(reference, "trials")
    if len(current) != meta["runs"] or not current:
        raise ValueError("wrong number of trials")
    for i, (new, old) in enumerate(zip(current, expected, strict=True), start=1):
        a, b = old.pop("run"), new.pop("run")
        if a != f"{baseline['batch']}.{i:04d}" or b != f"{meta['batch']}.{i:04d}" or a == b:
            raise ValueError(f"incorrect run mapping at {i}")
        if new != old:
            raise ValueError(f"{b}: trial differs from {a}")
        if raw:
            try:
                compare_raw(record(raw, a), record(folder, b), "extra_drag" not in baseline)
            except ValueError as error:
                raise ValueError(f"{a} vs {b}: {error}") from error
    print(
        meta["batch"],
        len(current),
        "matched trials",
        "including records" if raw else "tables only",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("batch", type=Path)
    parser.add_argument("--raw", type=Path, help="original batch with archived records")
    args = parser.parse_args()
    compare(args.batch, args.raw)
