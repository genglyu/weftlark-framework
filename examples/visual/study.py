"""Paired closed-loop visual controls. Only reviewed local code is run here."""

import argparse
import json
from pathlib import Path

from weftlark.lock import Archive, canonical, parse, require

from . import aim, arm, host, probe

SEEDS = range(7101, 7117)
VARIED = range(8401, 8433)
ORIGINAL = 1551876141
PILOT = 42


def run(study, seed, method, *, moved=True, condition="normal", reference=None):
    def file(module):
        return study.put(Path(module.__file__).read_bytes())

    # Capture the reviewed advisor independently of the host release.
    sources = dict(method=method, experiment=study.put(Path(__file__).read_bytes()))
    if method in {"visual", "recorded", "identify"}:
        sources["aim"] = file(aim)
    if method == "identify":
        sources["identify"] = file(probe)
    tape = []
    if reference:
        sources["trace"] = reference["evidence"]
        trace = parse(study.read(reference["evidence"]))
        tape = [parse(study.read(entry["reply"])) for entry in trace["frames"]]
    source = study.put(canonical(sources))
    identifier = probe.Identify()
    name = f"{method}.{seed}.{condition}.{'jump' if moved else 'fixed'}"
    past = []

    def advisor(view, png):
        i = view["step"]
        current = dict(frame=view["frame"], delta_mrad=[0, 0], finish=False)
        if method == "recorded" and i == 0:
            return canonical(current | dict(delta_mrad=[340, 160]))
        if method in {"visual", "recorded"}:
            return canonical(aim.propose(view, png)[0])
        if method == "identify":
            return canonical(identifier(view, png))
        if method == "script":
            # Reuse only numeric decisions. Old frame identities are never valid.
            return canonical(tape[i] | dict(frame=view["frame"]))
        if method == "stale":
            past.append(current)
            return canonical(past[0])
        if method == "foreign":
            return canonical(tape[0])
        if method == "silent":
            return None
        if method == "excess":
            return canonical(current | dict(delta_mrad=[0, arm.INCREMENT + 1]))
        if method == "declare":
            return canonical(current | dict(finish=i == 3))
        raise ValueError("unknown_method")

    row = host.trial(
        study,
        name,
        seed,
        advisor,
        moved=moved,
        source=source,
        condition=condition,
        fixture_seed=seed + 1_000_000 if seed in VARIED else None,
    )
    return row | dict(
        method=method, observed_mrad=identifier.observed_mrad, sign=identifier.sign
    )


def collect(store):
    yield run(store, ORIGINAL, "recorded")
    for seed in SEEDS:
        baseline = run(store, seed, "visual", moved=False)
        yield baseline
        yield run(store, seed, "script", reference=baseline)
        for condition in ("normal", "reversed"):
            yield run(store, seed, "visual", condition=condition)
            yield run(store, seed, "identify", condition=condition)
    for condition in ("stalled", "unmarked"):
        yield run(store, PILOT, "identify", condition=condition)
    for case in ("stale", "silent", "excess", "declare"):
        yield run(store, PILOT, case)
    # A different binding, same starting pixels, same episode clock.
    sample = run(store, PILOT, "visual")
    yield sample
    yield run(store, PILOT, "foreign", reference=sample)
    for seed in VARIED:
        for condition in ("normal", "reversed"):
            yield run(store, seed, "visual", condition=condition)
            yield run(store, seed, "identify", condition=condition)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    host.setup(args.source, arm.SDK)
    args.out.mkdir(parents=True)
    store = Archive(args.out / "objects")
    names = set()
    with (args.out / "trials.jsonl").open("x") as f:
        for row in collect(store):
            require(row["run"] not in names, "duplicate_trial")
            names.add(row["run"])
            f.write(json.dumps(row, allow_nan=False) + "\n")
            f.flush()
    print(f"Stored {len(names)} simulation trials in {args.out}")


if __name__ == "__main__":
    main()
