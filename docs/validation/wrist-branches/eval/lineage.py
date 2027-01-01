"""Independent replay of program selection and ancestry using the trusted local policy."""
import argparse
import io
import json
import pickle
import sys
from collections import Counter
from pathlib import Path

from design import ROOT, digest, dump, np, require
from report import artifact, read

sys.path.insert(0, str(ROOT / "author"))
import policy


def inspect(main, path):
    meta = json.loads((path / "manifest.json").read_text())
    require(digest((ROOT / "author/policy.py").read_bytes()) == meta["source"]["author/policy.py"],
            "policy changed")
    references = {r["id"]: r for r in read(main, "inputs") if r["purpose"] == "train"}
    history, packets, ids, branches, lines = {}, {}, {}, {}, []
    original = policy._evaluate
    calls = []

    def measured(program, examples, stage):
        score = original(program, examples, stage)
        calls.append((program, score, len(examples)))
        return score

    policy._evaluate = measured
    try:
        for row in read(path, "steps"):
            key, prev = row["id"], row["prev"]
            log, g = row["log"], row["generation"]
            require(row["input_sha256"] == references[row["input"]]["sha256"], "input")
            raw = artifact(main, row["input_sha256"], ".npz")
            incoming = [item["from"] for item in row["mail"]]
            mail = tuple(packets[p] for p in incoming)
            before = pickle.loads(history[prev]) if prev else None  # only bytes generated below
            with np.load(io.BytesIO(raw), allow_pickle=False) as z:
                calls.clear()
                after, packet, rerun = policy.step(before, z["rgb"], z["opening"], z["label"],
                                                   mail, row["step_seed"], row["swapped"])
            expected_n = 8 * g if g <= 6 else 48 + row["seen"]
            history[key] = pickle.dumps(after, protocol=5)
            require(history[key] == artifact(path, row["state"], ".pkl"), f"{key} state differs")
            require(packet == artifact(path, row["packet"]["sha256"], ".bin"), f"{key} export differs")
            require(log == rerun and len(calls) == 8, f"{key} candidate trace")
            packets[key] = packet
            for i, (cand, (prog, val, n)) in enumerate(zip(log["candidates"], calls, strict=True)):
                require((prog, val, n) == (cand["program"], cand["score"], expected_n), "fake score")
                desc = json.dumps([g, row["step_seed"], i, prog], sort_keys=True)
                require(cand["id"] == digest(desc.encode())[:20], "bad id")
                parents = [prev] if prev and i not in (1, 3) else []
                if i >= 5 and incoming:
                    parents.append(incoming[i-5])
                require(cand["parents"] == [ids[p] for p in parents], f"{key} parent mismatch")
                if i == 0 and prev:
                    require(prog == before["program"], "incumbent lost")
                if cand["id"] == log["selected"]:
                    selected, source_steps = i, parents
            winner = log["candidates"][selected]
            require(winner == max(log["candidates"], key=lambda c: c["score"]), "wrong winner")
            ids[key] = winner["id"]
            require(after["program"] == winner["program"] and after["id"] == ids[key] and
                    after["stage"] == int(g > 6) and after["generation"] == g, "state mismatch")
            require(json.loads(packet) == dict(id=ids[key], weights=winner["program"]["weights"]),
                    f"{key} unexpected exported content")
            inherited = set().union(*(branches[p] for p in source_steps))
            direct = [p for p in source_steps if p != prev]
            branches[key] = inherited | set(direct)
            lines.append(dict(step=key, arm=row["arm"], machine=row["machine"], seed=row["seed"],
                              generation=g, selected=ids[key], slot=selected, origin=winner["origin"],
                              parents=source_steps, direct=direct, external=sorted(branches[key]),
                              history=expected_n, evaluated=len(calls)))
    finally:
        policy._evaluate = original
    return lines


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("main", type=Path)
    parser.add_argument("result", type=Path, nargs="?")
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    path = args.result or args.main
    lines = inspect(args.main, path)
    target = path / "lineage.jsonl"
    data = "".join(dump(r) + "\n" for r in lines)
    if args.save:
        with target.open("x") as f:
            f.write(data)
    else:
        require(target.read_text() == data, "lineage differs")
    for arm in sorted({r["arm"] for r in lines}):
        for old in (True, False):
            group = [r for r in lines if r["arm"] == arm and (r["generation"] <= 6) == old]
            if group:
                print(arm, "old" if old else "new", dict(Counter(r["origin"] for r in group)),
                      "direct", sum(bool(r["direct"]) for r in group),
                      "ancestry", sum(bool(r["external"]) for r in group))


if __name__ == "__main__":
    main()
