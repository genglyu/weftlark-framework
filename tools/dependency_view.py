"""Render the local five-station example, optionally with the reviewed 64-station trace."""

import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRACE = "d988366850ed338ca0a2f0d78e572ba026960fd290f7f52b024a205456545840"


def point(check, path):
    if check["actual"] is not None:
        raise ValueError("this view covers only simulations without write records")
    return dict(
        job=check["job"],
        last=check["last_block_ns"],
        access=check["access"],
        health=check["health"],
        decision=check["decision"],
        veto=check["veto"],
        path=[[p["provider"], p["member"]] for p in path],
    )


def scene(record, group, kind, lag):
    return dict(
        group=group,
        kind=kind,
        lag=lag,
        fault=record["occurred_ns"],
        detected=record["detected_ns"],
        registered=record["registered_ns"],
        checks=[],
    )


def prepare(five, archive):
    data = []
    if archive:
        raw = archive.read_bytes()
        if hashlib.sha256(raw).hexdigest() != TRACE:
            raise ValueError("different archive trace, recheck before comparing")
        report = json.loads((ROOT / "docs/validation/hotplug/dependencies.json").read_text())
        for row in map(json.loads, raw.splitlines()):
            i = row["case"]
            info = report["cases"][i]
            if len(data) == i:
                data.append(scene(row, info["layout"], info["loss"], info["lag"]))
            data[i]["checks"].append(point(row, row["clock_path"]))
        if len(data) != 45 or any(len(d["checks"]) != 64 for d in data):
            raise ValueError("incomplete archive")
    sample = json.loads(five.read_text(encoding="utf-8"))
    for name, run in sample["runs"].items():
        d = scene(run, "demo", name, None)
        for event, path in zip(run["checks"], sample["three_levels"], strict=True):
            d["checks"].append(point(event, path))
        data.append(d)
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("five", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--archive", type=Path)
    args = parser.parse_args()
    records = prepare(args.five, args.archive)
    content = json.dumps(records, separators=(",", ":"), allow_nan=False).replace(
        "<", "\\u003c"
    )
    template = Path(__file__).with_suffix(".html").read_text(encoding="utf-8")
    if template.count("<!--DATA-->") != 1:
        raise ValueError("missing template")
    with args.output.open("x", encoding="utf-8") as f:
        f.write(template.replace("<!--DATA-->", content))
