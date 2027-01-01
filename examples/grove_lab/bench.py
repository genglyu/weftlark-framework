"""Freeze a private benchmark, assess two reviewed programs and export independent input."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

import measures
from world import COUNTS, LANES, SEEDS, digest, encode, feedback, generate, records

HERE = Path(__file__).resolve().parent
SOURCES = ("PLAN.md", "TASK.md", "bench.py", "world.py", "measures.py", "worker.py")


def lines(rows):
    return b"".join(encode(x) + b"\n" for x in rows)


def load_rows(path):
    return [json.loads(line) for line in path.read_bytes().splitlines()]


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() != data:
            raise ValueError(f"refusing to replace {path}")
    else:
        with path.open("xb") as f:
            f.write(data)


def save(path, value):
    write(path, encode(value) + b"\n")


def hashes(directory, names):
    return {name: sha256((directory / name).read_bytes()).hexdigest() for name in names}


def verify(directory):
    lock = json.loads((directory / "lock.json").read_bytes())
    if lock["scripts"] != hashes(HERE, SOURCES) or lock["files"] != hashes(directory, lock["files"]):
        raise ValueError(f"seal mismatch at {directory}")
    if lock["python"] != sys.version.split()[0]:
        raise ValueError("use the interpreter recorded at the freeze")
    return digest(lock)


def seal(directory, names, **meta):
    lock = dict(scripts=hashes(HERE, SOURCES), files=hashes(directory, names),
                python=sys.version.split()[0], **meta)
    save(directory / "lock.json", lock)
    return verify(directory)


def prepare(root):
    private = root / "sealed"
    practice, extra, rows = generate()
    counts = {"practice": len(practice), "extra": len(extra)}
    counts.update({g: len(xs) for g, (xs,) in measures.by_group(rows) if g != "all"})
    if counts != COUNTS:
        raise ValueError(counts)
    inputs = dict(practice=records(practice, SEEDS["practice_order"]),
                  records=records(extra, SEEDS["extra_order"]))
    all_rows = {**inputs, "practice_truth": practice, "records_truth": extra, "holdout": rows}
    for name, data in all_rows.items():
        write(private / (name + ".jsonl"), lines(data))
    old = [measures.baseline(x) for x in rows]
    summary = measures.truth(rows)
    if (summary["hidden"]["full"]["mixed"] != 64 or
            summary["collision"]["old"]["mixed"] != 96 or
            summary["all"]["full"]["mixed"] != 64):
        raise ValueError("wrong collision design")
    save(private / "truth.json", summary)
    write(private / "old.jsonl", lines(old))
    names = [name + ".jsonl" for name in all_rows] + ["truth.json", "old.jsonl"]
    stamp = seal(private, names, seeds=SEEDS, counts=COUNTS)
    write(root / "author" / "TASK.md", (HERE / "TASK.md").read_bytes())
    write(root / "author" / "practice.jsonl", (private / "practice.jsonl").read_bytes())
    print("sealed", stamp)


def phase(source, name, inputs):
    # No IDs or hidden fields in the child input. Equal inputs are evaluated once.
    keys = {encode(value) for value in inputs}
    order = sorted(keys, key=lambda x: sha256(x).digest())

    def execute(ordered):
        payload = dict(source=source, phase=name, inputs=[json.loads(key) for key in ordered])
        result = subprocess.run([sys.executable, "-I", "-S", "-B", str(HERE / "worker.py")],
                                input=encode(payload), stdout=subprocess.PIPE, timeout=60, check=True)
        return dict(zip(ordered, json.loads(result.stdout), strict=True))

    out = execute(order)
    repeated = execute(order[::-1])
    if any(encode(out[key][0]) != encode(repeated[key][0]) for key in keys):
        raise ValueError("inconsistent output on reverse replay")
    return [out[encode(value)] for value in inputs]


def assess(rows, source):
    states = phase(source, "summarize", [[x["observation"]] for x in rows])
    decisions = phase(source, "decide", [[state] for state, _ in states])
    reviews = phase(source, "review", [[state, feedback(a, x["times"])]
                                       for x, (state, _) in zip(rows, states, strict=True)
                                       for a in LANES])
    result = []
    for i, ((state, project), (decision, decide)) in enumerate(zip(states, decisions, strict=True)):
        review = dict(zip(LANES, reviews[3*i:3*i+3], strict=True))
        ops = dict(summarize=project, decide=decide, before=project + decide,
                   review_three=sum(op for _, op in review.values()))
        result.append(dict(state=state, **decision, review={a: r[0] for a, r in review.items()},
                           ops=ops))
    return result


def verify_version(root, version):
    stamp = verify(root / version)
    meta = json.loads((root / version / "lock.json").read_bytes())
    if meta["suite"] != verify(root / "sealed"):
        raise ValueError("unexpected suite")
    return stamp


def reveal(root):
    version = verify_version(root, "v1")
    data = (root / "sealed" / "records.jsonl").read_bytes()
    save(root / "release.json", dict(v1=version, records_sha256=sha256(data).hexdigest()))
    write(root / "author" / "records.jsonl", data)
    print("released", len(data.splitlines()))


def score(root, version, path):
    suite = verify(root / "sealed")
    if version == "v1":
        if (root / "release.json").exists() or (root / "author" / "records.jsonl").exists():
            raise ValueError("supplement already released")
    else:
        release = json.loads((root / "release.json").read_bytes())
        expected = hashes(root / "sealed", ("records.jsonl",))
        if (release != dict(v1=verify_version(root, "v1"), records_sha256=expected["records.jsonl"])
                or hashes(root / "author", ("records.jsonl",)) != expected):
            raise ValueError("unverified supplement")
    data = path.read_bytes()
    if len(data) > 16 * 1024:
        raise ValueError("source exceeds 16 KiB")
    out = root / version
    write(out / "model.py", data)
    rows = load_rows(root / "sealed" / "holdout.jsonl")
    predictions = assess(rows, data.decode("utf-8"))
    write(out / "predictions.jsonl", lines(predictions))
    stamp = seal(out, ("model.py", "predictions.jsonl"), suite=suite, version=version)
    print(version, stamp)


def audit(root):
    suite = verify(root / "sealed")
    versions = {v: verify_version(root, v) for v in ("v1", "v2")}
    rows = load_rows(root / "sealed" / "holdout.jsonl")
    results = {"old": load_rows(root / "sealed" / "old.jsonl")}
    results.update({v: load_rows(root / v / "predictions.jsonl") for v in versions})
    if any(len(ps) != len(rows) for ps in results.values()):
        raise ValueError("missing predictions")
    output = []
    summary = dict(suite=suite, versions=versions, groups={}, transfer={}, null_states={})
    for i, x in enumerate(rows):
        ids = {v: digest(ps[i]["state"]) for v, ps in results.items()}
        output.append(dict(group=x["group"], observation=x["observation"], k=x["k"],
                           times=x["times"], states=ids))
    for v, ps in results.items():
        summary["null_states"][v] = [i for i, p in enumerate(ps) if p["state"] is None]
        summary["transfer"][v] = measures.transfer(rows, ps)
    for group, (xs, *values) in measures.by_group(rows, *results.values()):
        models = dict(zip(results, values, strict=True))
        group_data = {v: measures.score(xs, ps) for v, ps in models.items()}
        for left, right in (("old", "v1"), ("old", "v2"), ("v1", "v2")):
            group_data[left + "_" + right] = measures.paired(xs, models[left], models[right])
        summary["groups"][group] = group_data
    write(root / "audit.jsonl", lines(output))
    save(root / "summary.json", summary)
    print("audit", len(rows), hashes(root, ("summary.json", "audit.jsonl")))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("prepare", "v1", "reveal", "v2", "audit"))
    parser.add_argument("root", type=Path)
    parser.add_argument("model", nargs="?", type=Path)
    args = parser.parse_args()
    if args.stage in ("v1", "v2"):
        if args.model is None:
            parser.error("expected path to frozen reviewed source")
        score(args.root, args.stage, args.model)
    else:
        if args.model is not None:
            parser.error("unexpected source")
        {"prepare": prepare, "reveal": reveal, "audit": audit}[args.stage](args.root)


if __name__ == "__main__":
    main()
