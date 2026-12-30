"""Execute one fresh, headless peripheral study. No scoring in the driver."""

import argparse
import platform
import time
from dataclasses import asdict
from pathlib import Path

import mujoco as mj

from examples.catch import bench, mujoco_plant, policy, search
from weftlark.lock import Archive, canonical, parse, require

from . import controls, matrix
from .hardware import Plant
from .host import Host


def publish(archive):
    program = policy.Program(**parse(matrix.PROGRAM.read_bytes()))
    base = archive.publish(bench.configuration(), bench.behavior(search.BASE))
    release = archive.publish(bench.configuration(), bench.behavior(program), parent=base)
    require(release == matrix.RELEASE, "release_changed")
    return release, program


def prepare(archive, scene, parts, release):
    plant = Plant(scene, parts)
    host = Host(plant, archive, release)
    return plant, host


def execute(archive, scene, route, seed, release, program, run):
    clock = time.perf_counter_ns
    start = clock()
    if route == "original":
        plant = mujoco_plant.Plant(scene)
        binding, extra = archive, {}
        scanned = resolved = ready = clock()
    else:
        parts = matrix.modules(route, seed)
        plant, host = prepare(archive, scene, parts, release)
        ready = clock()
        catalog = host.scan()
        scanned = clock()
        program = host.bind(catalog)
        resolved = clock()
        binding = plant.binding
        extra = dict(
            modules=[asdict(m) for m in parts], ignored=host.ignored, plan_id=binding.plan_id
        )
    row = bench.episode(lambda _: plant, binding, scene, program, run, release=release)
    final = clock()
    if route != "original":
        extra.update(
            rechecked=binding.rechecked,
            telemetry=archive.put(canonical(dict(reads=plant.reads, writes=plant.writes))),
        )
    return dict(
        route=route,
        seed=seed,
        row=row,
        elapsed_ns=dict(
            setup=ready - start,
            discover=scanned - ready,
            resolve_and_load=resolved - scanned,
            episode_including_claim=final - resolved,
            total=final - start,
        ),
        **extra,
    )


def run(out):
    files = matrix.unchanged()
    out.mkdir(parents=True, exist_ok=False)
    archive = Archive(out / "objects")
    # Keep perturbation code and the exact matrix outside the resolver's
    # inputs, but retain the executable experiment independently for review.
    harness = {
        name: archive.put(Path(path).read_bytes())
        for name, path in (
            ("study", __file__),
            ("matrix", matrix.__file__),
            ("controls", controls.__file__),
        )
    }
    release, program = publish(archive)
    # Rotate execution order. Replicates vary module IDs and sensor addresses,
    # never the application, physics or task matrix.
    rows = []
    for i, scene in enumerate(matrix.SCENES):
        choices = [("original", 0)] + [
            (route, seed) for seed in matrix.SEEDS for route in matrix.ROUTES[1:]
        ]
        j = i % len(choices)
        for route, seed in choices[j:] + choices[:j]:
            name = f"plug.{i}.{route}.{seed}"
            rows.append(execute(archive, scene, route, seed, release, program, name))
    data = dict(
        inputs=files,
        harness=harness,
        release=release,
        mujoco=mj.__version__,
        python=platform.python_version(),
        seeds=matrix.SEEDS,
        rows=rows,
        controls=controls.run(archive, release),
    )
    require(matrix.unchanged() == files, "application_changed")
    (out / "study.json").write_bytes(canonical(data))
    print(f"{len(rows)} paired runs saved in {out}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    run(parser.parse_args().out)
