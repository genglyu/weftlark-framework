"""Offline search only. No search, rollout or training access in policy.py."""

from dataclasses import asdict
from itertools import product
from pathlib import Path

from weftlark.lock import canonical

from .bench import Scene, episode
from .policy import Program

BASE = Program(170, 46, 1)
PRACTICE = (Scene(240), Scene(260), Scene(250, fault="pulse"))
GRID = tuple(Program(*p) for p in product((205, 185, 165, 145), range(16, 105, 4), (1, 2)))


def search(plant, archive, base):
    candidates = []
    rows = []
    for i, program in enumerate(GRID):
        results = [
            episode(plant, archive, scene, program, f"train.{i}.{j}", parent=base)
            for j, scene in enumerate(PRACTICE)
        ]
        rows.extend(results)
        if not all(
            r["grade"] == "success"
            and r["truth"]
            and r["attention"] == 0
            and r["clearance_mm"] is not None
            and r["clearance_mm"] >= 3.0
            for r in results
        ):
            continue
        candidates.append(
            (sum(r["reads"] for r in results), -min(r["clearance_mm"] for r in results), i)
        )
    if not candidates:
        raise RuntimeError("no eligible trigger")
    _, _, idx = min(candidates)
    method = canonical(
        dict(
            search=archive.put(Path(__file__).read_bytes()),
            source="MuJoCo deterministic grid",
            candidates=len(GRID),
            feasible=len(candidates),
            selected=asdict(GRID[idx]),
        )
    )
    return GRID[idx], rows, method
