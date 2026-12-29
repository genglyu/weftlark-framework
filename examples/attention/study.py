"""Fixed cohorts. Form the local candidate before running any evaluation case."""

import argparse
import math
import sys
from pathlib import Path

from examples.visual import arm
from weftlark.lock import Archive, canonical, require

from . import feedback, memory, replay
from .bench import Scene, trial

TEACHING = range(9101, 9117)
HISTORICAL = range(8401, 8433)
HELD_OUT = range(9501, 9533)
CHALLENGE = range(9701, 9709)
DIAGNOSTIC = range(10301, 10333)
ABLATION = range(11401, 11433)
METHODS = ("visual", "probe", "analytic", "ask", "memory", "confirm")


def evaluation():
    # Revisit the old endpoints on the advancing clock, including the lucky passes.
    for seed in HISTORICAL:
        for method in ("visual", "ask"):
            yield "history", Scene(seed, "reversed", method)
    for seed in HELD_OUT:
        for direction in ("normal", "reversed"):
            for method in METHODS:
                yield direction, Scene(seed, direction, method)
        # Same initial frame and load. A second comparison tests persistence.
        for duration in (1, 2):
            for method in ("probe", "analytic", "ask", "memory", "confirm"):
                yield f"load{duration}", Scene(seed, method=method, load_ticks=duration)
            yield (
                f"load{duration}",
                Scene(seed, method="confirm", load_ticks=duration, advice="retest"),
            )
    for seed in CHALLENGE:
        for delay in (1, 2, 3, 4):
            yield f"delay{delay}", Scene(seed, "reversed", delay=delay)
        for advice in ("wrong", "silence"):
            yield advice, Scene(seed, "reversed", advice=advice)
        for tag, blind in [
            ("start", (0,)),
            ("compare", (1,)),
            ("review", (3,)),
            ("both", (3, 4)),
            ("resume", (4,)),
            ("final", (12,)),
        ]:
            yield "lost." + tag, Scene(seed, "reversed", blind=blind)
        yield "forced", Scene(seed, "stalled", advice="negative")
        yield "stalled", Scene(seed, "stalled", method="confirm")
        yield "unmarked", Scene(seed, "unmarked")
        yield "disconnect", Scene(seed, failure_at=2, method="confirm")
        yield "disconnect.later", Scene(seed, "reversed", failure_at=4, method="confirm")
        yield (
            "disconnect.test",
            Scene(seed, method="confirm", load_ticks=1, advice="retest", failure_at=5),
        )
        yield "fixed", Scene(seed, "reversed", jump_at=None)
        yield "fixed", Scene(seed, "reversed", method="confirm", jump_at=None)

    # New seeds. Give the passive and active check the same time, training
    # examples, diagnostic advisor, servo parameters, and initial observations.
    for seed in DIAGNOSTIC:
        for method in ("confirm", "active"):
            for direction, load in (
                ("normal", 0),
                ("reversed", 0),
                ("normal", 1),
                ("normal", 2),
                ("normal", 4),
                ("normal", 6),
            ):
                tag = direction if not load else f"load{load}"
                yield (
                    f"new.{tag}",
                    Scene(seed, direction, method, load_ticks=load, advice="retest"),
                )
    for seed in CHALLENGE:
        yield "denied", Scene(seed, "reversed", "active", probe_allowed=False)
        yield "denied", Scene(seed, "normal", "probe", probe_allowed=False)
        yield "lost.test", Scene(seed, "reversed", "active", blind=(2,))

    # Same active diagnosis on previously unused seeds. Only the eligibility
    # bounds change. Keep the non-empirical baseline identifiable in Lock 1.
    for seed in ABLATION:
        for direction, load in (
            ("normal", 0),
            ("reversed", 0),
            ("normal", 2),
            ("normal", 4),
            ("normal", 6),
        ):
            label = direction if not load else f"load{load}"
            for source in ("fitted", "authored"):
                yield (
                    f"{source}.{label}",
                    Scene(seed, direction, "active", load_ticks=load, advice="retest"),
                )


def group(tag, scene):
    suffix = ".retest" if scene.advice == "retest" else ""
    return f"{tag}.{scene.method}{suffix}"


def identity(tag, scene):
    return f"{group(tag, scene)}.{scene.seed}"


def practice(rows, store):
    samples = [memory.extract(store, r["evidence"]) for r in rows]
    valid = [s for s in samples if s is not None]
    fitted = {k: memory.fit(valid, check=v) for k, v in memory.CHECKS.items()}
    # The fixed rule needs only the base release ID. It accepts any
    # sufficiently large positive shoulder excitation when the entire
    # observed arm fits the opposite hypothesis, without a fitted angle box.
    limit = math.ceil(math.pi * 1e6)
    fitted["authored"] = canonical(
        dict(
            version=1,
            parent=rows[0]["release"],
            assumed=1,
            corrected=-1,
            check="turn",
            support=[],
            origin="fixed_geometry",
            bounds=dict(
                shoulder_mrad=[feedback.MIN_DIAGNOSTIC_MRAD, arm.INCREMENT],
                elbow_mrad=[-arm.INCREMENT, arm.INCREMENT],
                seen_urad=[-limit, limit],
            ),
        )
    )
    return fitted


def select(candidates, tag, scene):
    return (
        candidates["authored"] if tag.startswith("authored.") else candidates.get(scene.method)
    )


def run(directory):
    directory.mkdir(parents=True, exist_ok=False)
    store = Archive(directory / "objects")
    teachers = []
    with (directory / "rows.jsonl").open("xb") as file:

        def execute(tag, scene, learned=None):
            row = trial(store, identity(tag, scene), scene, learned)
            file.write(canonical(row) + b"\n")
            file.flush()
            return row

        for seed in TEACHING:
            scene = Scene(seed, "reversed")
            row = execute("teach", scene)
            replay.verify(store, row, scene)
            teachers.append(row)
        learned = practice(teachers, store)
        (directory / "candidates.json").write_bytes(
            canonical({k: store.put(v) for k, v in learned.items()})
        )
        cases = list(evaluation())
        require(len({identity(tag, s) for tag, s in cases}) == len(cases), "duplicate_trial")
        print(
            f"Fit from {len(teachers)} reviewed trials. Starting {len(cases)} comparisons.",
            file=sys.stderr,
        )
        for i, (tag, scene) in enumerate(cases, 1):
            execute(tag, scene, select(learned, tag, scene))
            if i % 100 == 0:
                print(f"Simulated {i}/{len(cases)}", file=sys.stderr)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("out", type=Path)
    run(cli.parse_args().out)
