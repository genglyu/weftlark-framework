"""Reconstruct counts from archived arrays and raw predictions. Never load pickles."""
import argparse
import io
import json
from collections import defaultdict
from pathlib import Path

from design import (FRAME_NS, MACHINES, MAX_PACKET, PLAN, SEEDS, STEP_NS, digest, dump,
                    input_plan, np, require, score, steps, tests, validate_input, validate_log)


def read(path, name):
    with (path / (name + ".jsonl")).open() as f:
        return [json.loads(line) for line in f]


def match(row, expected):
    for k, v in expected.items():
        require(row[k] == v, f"{row['id']} mismatch in {k}")


def artifact(path, sha, ext):
    require(len(sha) == 64 and all(c in "0123456789abcdef" for c in sha), "invalid digest")
    data = (path / "artifacts" / (sha + ext)).read_bytes()
    require(digest(data) == sha, f"digest mismatch for {sha}")
    return data


def check_inputs(path):
    seen, data, refs = set(), {}, {}
    with np.load(path / "sources/public/demo.npz", allow_pickle=False) as z:
        seen.update(digest(x.tobytes()) for x in z["rgb"])
    plan = [row for mode in ("train", "test") for row in input_plan(mode)]
    for row, expected in zip(read(path, "inputs"), plan, strict=True):
        match(row, expected)
        raw = artifact(path, row["sha256"], ".npz")
        require(row["bytes"] == len(raw), "input length mismatch")
        with np.load(io.BytesIO(raw), allow_pickle=False) as z:
            batch = dict(z)
        validate_input(batch, row["n"])
        for image in batch.pop("rgb"):
            sha = digest(image.tobytes())
            require(sha not in seen, "repeated RGB frame in demo/training/held-out data")
            seen.add(sha)
        refs[row["id"]] = row["sha256"]
        if row["purpose"] == "test":
            data[row["id"]] = batch
    return refs, data


def check_steps(path, refs):
    actual, by_id, sent = read(path, "steps"), {}, defaultdict(list)
    for row, (plan, senders) in zip(actual, steps(), strict=True):
        match(row, plan)
        key, prev = row["id"], row["prev"]
        artifact(path, row["state"], ".pkl")
        packet = row["packet"]
        size = len(artifact(path, packet["sha256"], ".bin"))
        require(size == packet["bytes"] <= MAX_PACKET, f"{key} packet size")
        mail = [{"from": s, **by_id[s]["packet"]} for s in senders]
        match(row, dict(mail=mail, input_sha256=refs[row["input"]], budget_ns=STEP_NS,
                        prev_state=by_id[prev]["state"] if prev else None))
        for s in senders:
            sent[s].append(key)
        parts = [row[k] for k in ("route_ns", "call_ns", "load_ns", "export_ns")]
        require(min(parts) >= 0 and 0 < sum(parts) == row["cpu_ns"] <= STEP_NS, f"{key} step CPU")
        validate_log(row["log"])
        if row["generation"] == 1 and row["arm"] == "S":
            independent = by_id[key.replace("-S-", "-I-")]
            match(row, {k: independent[k] for k in ("state", "packet", "log")})
        by_id[key] = row
    for row in actual:
        require(row["to"] == sent[row["id"]], "outgoing mail mismatch")
    return by_id


def check_tests(path, refs, data, by_id):
    rows, scores = read(path, "tests"), defaultdict(dict)
    for row, plan in zip(rows, tests(), strict=True):
        match(row, plan)
        batch = data[row["input"]]
        n = len(batch["label"])
        match(row, dict(input_sha256=refs[row["input"]], state=by_id[row["step"]]["state"],
                        n=n, budget_ns=n*FRAME_NS, singleton_equal=True, unchanged=True))
        require(all(0 < row[k] <= row["budget_ns"] for k in ("cpu_ns", "single_ns")), "inference CPU")
        parts, marks = score(batch, row["pred"])
        phase, seen, arm = row["phase"], row["seen"], row["arm"]
        key = (phase, seen, row["seed"], row["machine"])
        scores[key][arm] = (parts, marks, row["pred"])
        compare = None
        if phase == "old" and seen == 8 and arm == "S":
            compare = scores[key]["I"]
        if phase == "new" and seen == 0 and arm == "F":
            compare = scores[key]["S"]
        if phase == "retest-new":
            compare = scores[("new", 32, *key[2:])][arm]
        require(compare is None or compare[2] == row["pred"], f"{row['id']} repeated prediction")
    return rows, scores


def counts(arms, baseline=None):
    groups = next(iter(arms.values()))[0]
    out = {}
    for arm, (_, marks, _) in arms.items():
        for name, mask in groups.items():
            out["arms", arm, name] = dict(n=int(mask.sum()),
                **{k: int((mask & v).sum()) for k, v in marks.items()})

    def pair(kind, key, a, b):
        now, before = a[1]["correct"], b[1]["correct"]
        for name, mask in groups.items():
            out[kind, key, name] = dict(gained=int((mask & now & ~before).sum()),
                                        lost=int((mask & ~now & before).sum()),
                                        both=int((mask & now & before).sum()),
                                        neither=int((mask & ~now & ~before).sum()))

    for a, b in ("SI", "FI", "SF"):
        if a in arms and b in arms:
            pair("pairs", a + "-" + b, arms[a], arms[b])
    if baseline is not None:
        for arm in arms:
            pair("since_swap", arm, arms[arm], baseline[arm if arm in baseline else "S"])
    return out


def grouped(scores):
    table = {}
    for (phase, seen, seed, machine), arms in scores.items():
        baseline = None
        if phase == "retest-old":
            baseline = scores["old", 48, seed, machine]
        if phase == "retest-new":
            baseline = scores["new", 0, seed, machine]
        stats = counts(arms, baseline)
        stages = [(phase, seen)]
        if phase == "new" and seen in PLAN["early_seen"]:
            stages.append(("early", None))
        for label, n in stages:
            for s, m in ((None, None), (seed, None), (None, machine), (seed, machine)):
                tool = m + 4 * (not label.endswith("old")) if m is not None else None
                row = table.setdefault((label, n, s, m), dict(phase=label, seen=n, seed=s,
                                                             machine=m, tool=tool))
                for (section, arm, group), values in stats.items():
                    target = row.setdefault(section, {}).setdefault(arm, {}).setdefault(group, {})
                    for key, val in values.items():
                        target[key] = target.get(key, 0) + val
    return list(table.values())


def costs(by_id, rows):
    out = {}
    for arm in "ISF":
        for stage in ("old", "new", "all"):
            group = [r for r in by_id.values() if r["arm"] == arm and
                     (stage == "all" or (r["generation"] <= 6) == (stage == "old"))]
            if not group:
                continue
            mail = [packet for r in group for packet in r["mail"]]
            out[f"{arm}-{stage}"] = dict(steps=len(group), candidates=8 * len(group),
                **{k: sum(r[k] for r in group) for k in
                   ("route_ns", "load_ns", "call_ns", "export_ns", "cpu_ns", "budget_ns")},
                max_ns=max(r["cpu_ns"] for r in group), packets=len(mail),
                delivered_bytes=sum(p["bytes"] for p in mail),
                produced_bytes=sum(r["packet"]["bytes"] for r in group),
                max_packet=max(r["packet"]["bytes"] for r in group))
        test = [r for r in rows if r["arm"] == arm]
        out[f"{arm}-predict"] = dict(batches=len(test), frames=sum(r["n"] for r in test),
            **{k: sum(r[k] for r in test) for k in ("cpu_ns", "budget_ns", "single_ns")},
            max_ns_per_frame=max(r["cpu_ns"]/r["n"] for r in test),
            max_single_ns_per_frame=max(r["single_ns"]/r["n"] for r in test))
    return out


def report(path, save=False):
    manifest = json.loads((path / "manifest.json").read_text())
    require(dump(manifest["plan"]) == dump(PLAN), "design differs")
    for folder, files in (("sources", manifest["source"]), ("", manifest["records"])):
        for key, expected in files.items():
            require(digest((path / folder / key).read_bytes()) == expected, "modified " + key)
    refs, data = check_inputs(path)
    by_id = check_steps(path, refs)
    rows, scores = check_tests(path, refs, data, by_id)
    groups = grouped(scores)
    overall = [g for g in groups if g["seed"] is None and g["machine"] is None]
    summary = dict(plan=PLAN, batches=len(data), steps=len(by_id), tests=len(rows),
                   costs=costs(by_id, rows), overall=overall)
    for name, payload in (("by_group.jsonl", "".join(dump(g) + "\n" for g in groups)),
                          ("summary.json", json.dumps(summary, ensure_ascii=False, allow_nan=False,
                                                      indent=2, sort_keys=True) + "\n")):
        if save:
            (path / name).write_text(payload)
        else:
            require((path / name).read_text() == payload, f"{name} differs")
    print(f"Verified {len(by_id)} steps, {len(rows)} tests, {len(groups)} group rows")
    for g in overall:
        print(g["phase"], g["seen"], " ".join(
            f"{a}={v['all']['correct']}/{v['all']['n']}" for a, v in g["arms"].items()))


def compare(a, b):
    for name in ("inputs", "steps", "tests"):
        for original, rerun in zip(read(a, name), read(b, name), strict=True):
            for row in (original, rerun):
                for key in ("route_ns", "load_ns", "call_ns", "export_ns", "cpu_ns", "single_ns"):
                    row.pop(key, None)
            require(original == rerun, f"{original['id']} not reproduced")
    print("All non-timing records agree")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("result", type=Path)
    parser.add_argument("--compare", type=Path)
    args = parser.parse_args()
    report(args.result)
    if args.compare:
        report(args.compare)
        compare(args.result, args.compare)
