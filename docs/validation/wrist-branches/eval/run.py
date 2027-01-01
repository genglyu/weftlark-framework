"""Run only a frozen policy and simulator, into a previously nonexistent directory."""
import argparse
import io
import json
import os
import platform
import sys
import types
from datetime import datetime, timezone
from pathlib import Path
from time import process_time_ns as clock

from design import (FRAME_NS, MACHINES, PLAN, ROOT, SEEDS, STEP_NS, THREADS, digest, dump,
                    input_plan, np, require, step_id, steps, tests, validate_input)
from workers import call


def write_json(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, allow_nan=False, indent=2) + "\n")


def sources():
    return {str(p.relative_to(ROOT)): p.read_bytes() for p in
            [ROOT / "author/policy.py", ROOT / "sim/sim.py", ROOT / "public/BRIEF.md",
             ROOT / "public/demo.npz", *sorted((ROOT / "eval").glob("*.py"))]}


def archive(path, sha, suffix, data):
    file = path / "artifacts" / (sha + suffix)
    if file.exists():
        require(file.read_bytes() == data, "inconsistent artifact bytes")
    else:
        file.write_bytes(data)


def append(path, name, row):
    with (path / (name + ".jsonl")).open("a") as f:
        print(dump(row), file=f)


def samples(path, make, purpose):
    inputs = {}
    for row in input_plan(purpose):
        rgb, opening, label, meta = make(row["tool"], row["data_seed"], row["n"])
        batch = dict(rgb=rgb, opening=opening, label=label, **meta)
        validate_input(batch, row["n"])
        buf = io.BytesIO()
        np.savez(buf, **batch)
        data = buf.getvalue()
        sha = digest(data)
        archive(path, sha, ".npz", data)
        append(path, "inputs", dict(**row, sha256=sha, bytes=len(data)))
        inputs[row["id"]] = (sha, rgb, opening, label)
    return inputs


def train(path, code, inputs):
    history, packets = {}, {}
    for row, senders in steps():
        key = row["id"]
        sha, rgb, opening, label = inputs[row["input"]]
        prev = history.get(row["prev"])
        state = (path / "artifacts" / (prev + ".pkl")).read_bytes() if prev else None
        require(row["prev"] is None or (prev and digest(state) == prev), f"{key} lost previous state")

        start = clock()
        mail, peers = [], []
        for sender in senders:
            payload = memoryview(packets[sender]).tobytes()
            peers.append(payload)
            mail.append({"from": sender, "sha256": digest(payload), "bytes": len(payload)})
        peers = tuple(peers)
        route = clock() - start
        frozen, packet, info = call(code, "step", state, rgb, opening, label, peers,
                                    row["step_seed"], row["swapped"])
        history[key], packets[key] = digest(frozen), packet
        archive(path, history[key], ".pkl", frozen)
        archive(path, info["packet"]["sha256"], ".bin", packet)
        cpu = route + info["load_ns"] + info["call_ns"] + info["export_ns"]
        to = [step_id(row["seed"], "S", row["generation"] + 1, j) for j in MACHINES
              if row["arm"] == "S" and row["generation"] < 12 and j != row["machine"]]
        append(path, "steps", dict(**row, **info, state=history[key], prev_state=prev,
                                   input_sha256=sha, mail=mail, to=to,
                                   route_ns=route, cpu_ns=cpu, budget_ns=STEP_NS))
        require(cpu <= STEP_NS, f"{key} CPU exceeded {cpu} > {STEP_NS} ns")
        if len(history) % 120 == 0:
            print(f"{len(history)} training calls frozen", flush=True)
    return history


def evaluate(path, code, inputs, history):
    for index, row in enumerate(tests(), 1):
        key = row["id"]
        sha, rgb, opening, _ = inputs[row["input"]]
        state_hash = history[row["step"]]
        state = (path / "artifacts" / (state_hash + ".pkl")).read_bytes()
        require(digest(state) == state_hash, f"{key} lost frozen state")
        cpu, pred = call(code, "batch", state, rgb, opening)
        single_ns, single = call(code, "single", state, rgb, opening)
        equal = np.array_equal(pred, single)
        budget = len(rgb) * FRAME_NS
        append(path, "tests", dict(**row, input_sha256=sha, state=state_hash,
                                   n=len(rgb), pred=pred.tolist(), cpu_ns=cpu, single_ns=single_ns,
                                   budget_ns=budget, singleton_equal=equal, unchanged=True))
        require(equal, f"{key} batch and singleton predictions differ")
        require(max(cpu, single_ns) <= budget,
                f"{key} prediction budget exceeded {cpu=}, {single_ns=}, {budget=}")
        if index % 120 == 0:
            print(f"{index} batches evaluated", flush=True)


def run(path):
    from report import report

    src = sources()
    hashes = {k: digest(v) for k, v in src.items()}
    require(len({r["data_seed"] for p in ("train", "test") for r in input_plan(p)} |
                {r["step_seed"] for r, _ in steps()}) == len(SEEDS) * 104, "seed collision")
    path.mkdir(parents=True, exist_ok=False)
    (path / "artifacts").mkdir()
    for key, data in src.items():
        p = path / "sources" / key
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    manifest = dict(plan=PLAN, source=hashes, started=datetime.now(timezone.utc).isoformat(),
                    python=sys.version, executable=sys.executable, numpy=np.__version__,
                    platform=platform.platform(), threads={k: os.environ[k] for k in THREADS})
    write_json(path / "manifest.json", manifest)
    sim = sys.modules["sim"] = types.ModuleType("sim")
    exec(compile(src["sim/sim.py"], "sim.py", "exec"), sim.__dict__)
    code = src["author/policy.py"]
    history = train(path, code, samples(path, sim.make, "train"))
    # Held-out frames are first generated after the last branch decision.
    evaluate(path, code, samples(path, sim.make, "test"), history)
    require(sources() == src, "source changed during evaluation")
    manifest.update(ended=datetime.now(timezone.utc).isoformat(),
                    records={f: digest((path / f).read_bytes()) for f in
                             ("inputs.jsonl", "steps.jsonl", "tests.jsonl")})
    write_json(path / "manifest.json", manifest)
    report(path, save=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    run(parser.parse_args().output)
