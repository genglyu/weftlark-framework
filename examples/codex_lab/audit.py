"""Verify the archived author, exact tool, local selections and simulator results."""

import argparse
import json
from pathlib import Path

from examples.authoring import audit, bench, study
from weftlark.codex import check_events
from weftlark.lock import Archive, canonical, parse, require

from . import package, physics, retune, slides


def inspect(root, binaries):
    receipt = study.load(package.FIXTURE, "author.json")
    # Only the first fixture's three scans were supplied to the CLI.
    job = study.load(root / "SharpaWave-lab", "study.json")
    first, _ = slides.request(root / "SharpaWave-room", expected=job["offer"])
    require(
        receipt["ticket"] == first.ticket and 0 < receipt["elapsed_ns"] < first.budget,
        "wrong_request",
    )
    answer = package.reviewed()
    check_events(receipt["events"])
    fixtures = {}
    for sdk in bench.MASSES_G:
        result = audit.audit(root, sdk, binaries)
        store = Archive(root / f"{sdk}-lab" / "objects")
        practice = study.load(root / f"{sdk}-lab", "practice.json")
        proposal = parse(store.read(parse(store.read(practice["receipt"]))["proposal"]))
        note = canonical({k: answer[k] for k in ("prediction", "limits")})
        require(
            result["tool"] == package.REVIEWED
            and store.read(result["tool"]) == answer["source"].encode()
            and store.read(proposal["knowledge"]["modes.json"]) == note,
            "different_tool",
        )
        offer = study.load(root / f"{sdk}-lab", "study.json")["offer"]
        _, logs = slides.public(root / f"{sdk}-room", expected=offer)
        regenerated = package.generate(answer["source"].encode(), logs, package.REVIEWED)
        require(regenerated == store.read(proposal["payload"]), "different_tables")
        require(result.pop("producer") in ("codex.cli", "reviewed.replay"), "unknown_producer")
        fixtures[sdk] = result
    shifted = retune.verify(root)
    episodes = shifted["episodes"] + sum(f["episodes"] for f in fixtures.values())
    physics.standard(root, episodes)
    return dict(
        tool=package.REVIEWED,
        fixtures=fixtures,
        shifted=shifted,
        episodes=episodes,
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("--bin", type=Path, default=Path("target/release"))
    cli.add_argument("--compare", type=Path)
    args = cli.parse_args()
    summary = inspect(args.root, args.bin)
    print(json.dumps(summary, sort_keys=True, indent=2))
    if args.compare:
        require(
            canonical(summary) == canonical(parse(args.compare.read_bytes())), "changed_result"
        )
