"""Transfer a named candidate, never the right to execute or an old result."""

import json
import sys
from pathlib import Path

from weftlark.lock import Archive, canonical, digest, parse, require

from .bench import episode
from .plan import HOLDOUT, OUTSIDE, acceptable, summary
from .policy import Program


def package(root, path):
    saved = parse((root / "summary.json").read_bytes())
    src = Archive(root / "objects")
    key = saved["enabled"]["release"]
    selected = parse(src.read(saved["promotion"]))
    require(selected["release_id"] == key, "wrong_release")
    release = parse(src.read(key))
    memory = parse(src.read(release["artifacts"]["memory"]))
    path.write_bytes(canonical(dict(release=release, program=memory, key=key)))


def compare(factory, archive, path):
    bundle = parse(path.read_bytes())
    release = archive.put(canonical(bundle["release"]))
    require(release == bundle["key"], "wrong_release")
    program = Program(**bundle["program"])
    require(
        digest(canonical(bundle["program"])) == bundle["release"]["artifacts"]["memory"],
        "wrong_memory",
    )
    rows = []
    for i, s in enumerate(HOLDOUT + OUTSIDE):
        row = episode(factory, archive, s, program, f"transfer.{i}", release=release)
        rows.append(row)
        binding = parse(archive.read(row["pin"]))
        plant = parse(archive.read(binding["artifacts"]["plant"]))
        # Keep raw evidence in the host-side log, never send to a remote service.
        print(
            "WEFTLARK_TRACE",
            json.dumps(
                dict(
                    record=parse(archive.read(row["evidence"])),
                    binding=binding,
                    model=archive.read(plant["model"]).decode("utf-8"),
                    calibration=parse(archive.read(binding["artifacts"]["calibration"])),
                ),
                separators=(",", ":"),
            ),
            flush=True,
        )
        print(
            "WEFTLARK",
            json.dumps(
                {"trial": i, "ok": acceptable(row) if i < len(HOLDOUT) else None, **row}
            ),
            flush=True,
        )
    scores = summary(rows[: len(HOLDOUT)])
    print("WEFTLARK", json.dumps({"scores": scores, "release": release}), flush=True)
    require(not scores["unexpected"], "rejected_transfer")


if __name__ == "__main__":
    package(Path(sys.argv[1]), Path(sys.argv[2]))
