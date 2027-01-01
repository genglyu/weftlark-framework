"""Mechanism control P: fill all three slots with copies of the previous local packet."""
import argparse
import io
import json
from datetime import datetime, timezone
from pathlib import Path

from design import (FRAME_NS, PLAN, ROOT, STEP_NS, digest, dump, np, require, score,
                    step_id, steps, tests, validate_log)
import report
import run


def schedule():
    for r, _ in steps():
        if r["arm"] == "I":
            g, seed, m = r["generation"], r["seed"], r["machine"]
            prev = step_id(seed, "P", g-1, m) if g > 1 else None
            yield dict(r, arm="P", id=step_id(seed, "P", g, m), prev=prev), [prev]*3 if prev else []


def trials():
    for r in tests():
        if r["arm"] == "I":
            yield dict(r, arm="P", id=r["id"].replace("-I-", "-P-"),
                       step=r["step"].replace("-I-", "-P-"))


def samples(main, purpose):
    inputs = {}
    for r in report.read(main, "inputs"):
        if r["purpose"] == purpose:
            sha = r["sha256"]
            with np.load(io.BytesIO(report.artifact(main, sha, ".npz")), allow_pickle=False) as z:
                inputs[r["id"]] = sha, z["rgb"], z["opening"], z["label"] if purpose == "train" else None
    return inputs


def execute(main, path):
    source = run.sources()
    base = json.loads((main / "manifest.json").read_text())
    hashes = {k: digest(v) for k, v in source.items()}
    require(all(hashes[k] == v for k, v in base["source"].items()), "frozen sources differ")
    require(dump(base["plan"]) == dump(PLAN), "design changed")
    path.mkdir(exist_ok=False, parents=True)
    (path / "artifacts").mkdir()
    for k, v in source.items():
        dest = path / "sources" / k
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(v)
    meta = dict(source=hashes, plan=PLAN, main=base["records"],
                control="P uses three copies of the last local packet at t=2..12. No external delivery.",
                started=datetime.now(timezone.utc).isoformat())
    run.write_json(path / "manifest.json", meta)
    for file, sha in base["records"].items():
        require(digest((main / file).read_bytes()) == sha, f"main record changed: {file}")

    # Replace only the experiment iterators in this process. The frozen runner,
    # policy and worker execute unchanged. 'to' lists external recipients only.
    run.steps, run.tests = schedule, trials
    code = source["author/policy.py"]
    history = run.train(path, code, samples(main, "train"))
    run.evaluate(path, code, samples(main, "test"), history)
    require(run.sources() == source, "source changed during the control")
    meta.update(ended=datetime.now(timezone.utc).isoformat(),
                records={f: digest((path / f).read_bytes()) for f in ("steps.jsonl", "tests.jsonl")})
    run.write_json(path / "manifest.json", meta)


def check(main, path, refs):
    meta = json.loads((path / "manifest.json").read_text())
    for folder, files in ((path / "sources", meta["source"]), (main, meta["main"]),
                          (path, meta["records"])):
        for file, sha in files.items():
            require(digest((folder / file).read_bytes()) == sha, f"modified {file}")
    seen = {}
    originals = {r["id"]: r for r in report.read(main, "steps")}
    for row, (plan, mail) in zip(report.read(path, "steps"), schedule(), strict=True):
        report.match(row, plan)
        key, prev, packet = row["id"], row["prev"], row["packet"]
        report.artifact(path, row["state"], ".pkl")
        size = len(report.artifact(path, packet["sha256"], ".bin"))
        require(size == packet["bytes"] <= PLAN["packet_bytes"], key)
        report.match(row, dict(mail=[{"from": s, **seen[s]["packet"]} for s in mail], to=[],
                               input_sha256=refs[row["input"]], budget_ns=STEP_NS,
                               prev_state=seen[prev]["state"] if prev else None))
        parts = [row[k] for k in ("route_ns", "call_ns", "load_ns", "export_ns")]
        require(min(parts) >= 0 and 0 < sum(parts) == row["cpu_ns"] <= STEP_NS, f"{key} CPU")
        validate_log(row["log"])
        if prev is None:
            orig = originals[key.replace("-P-", "-I-")]
            report.match(row, {k: orig[k] for k in ("state", "packet", "log")})
        seen[key] = row
    return seen


def grouped(scores):
    result = {}
    for (phase, seen, seed, m), arms in scores.items():
        arms = {a: arms[a] for a in "ISP"}
        base = None
        if phase.startswith("retest-"):
            key = ("old", 48) if phase.endswith("old") else ("new", 0)
            base = scores[(*key, seed, m)]
        stats = report.counts(arms, base)
        for a, b in ("PI", "SP"):
            before, now = (arms[x][1]["correct"] for x in (b, a))
            for name, mask in arms[a][0].items():
                stats["pairs", f"{a}-{b}", name] = dict(
                    gained=int((mask & now & ~before).sum()), lost=int((mask & before & ~now).sum()),
                    both=int((mask & now & before).sum()), neither=int((mask & ~now & ~before).sum()))
        stage = [(phase, seen)]
        if phase == "new" and seen in PLAN["early_seen"]:
            stage.append(("early", None))
        for label, n in stage:
            for s, machine in ((None, None), (seed, None), (None, m), (seed, m)):
                tool = machine + 4 * (not label.endswith("old")) if machine is not None else None
                r = result.setdefault((label, n, s, machine), dict(phase=label, seen=n, seed=s,
                                                                    machine=machine, tool=tool))
                for (section, arm, group), f in stats.items():
                    vals = r.setdefault(section, {}).setdefault(arm, {}).setdefault(group, {})
                    for k, v in f.items():
                        vals[k] = vals.get(k, 0) + v
    return list(result.values())


def verify(main, path, save):
    refs, data = report.check_inputs(main)
    primary = report.check_steps(main, refs)
    _, scores = report.check_tests(main, refs, data, primary)
    history = check(main, path, refs)
    rows = report.read(path, "tests")
    for r, plan in zip(rows, trials(), strict=True):
        report.match(r, plan)
        batch = data[r["input"]]
        n = len(batch["label"])
        report.match(r, dict(input_sha256=refs[r["input"]], state=history[r["step"]]["state"],
                             n=n, budget_ns=n*FRAME_NS, singleton_equal=True, unchanged=True))
        require(all(0 < r[k] <= r["budget_ns"] for k in ("cpu_ns", "single_ns")), "inference CPU")
        key = r["phase"], r["seen"], r["seed"], r["machine"]
        if key[:2] == ("old", 8):
            require(scores[key]["I"][2] == r["pred"], "I and P differ before mail")
        if key[0] == "retest-new":
            require(scores["new", 32, *key[2:]]["P"][2] == r["pred"], "inconsistent repeat")
        scores[key]["P"] = (*score(batch, r["pred"]), r["pred"])
    groups = grouped(scores)
    overall = [r for r in groups if r["seed"] is None and r["machine"] is None]
    timing = {}
    for label in ("old", "new", "all"):
        group = [r for r in history.values() if label == "all" or (r["generation"] <= 6) == (label == "old")]
        copies = [p for r in group for p in r["mail"]]
        timing[label] = dict(steps=len(group), candidates=8*len(group), external_bytes=0,
            local_copies=len(copies), local_bytes=sum(p["bytes"] for p in copies),
            produced_bytes=sum(r["packet"]["bytes"] for r in group),
            max_packet=max(r["packet"]["bytes"] for r in group), max_ns=max(r["cpu_ns"] for r in group),
            **{k: sum(r[k] for r in group) for k in
               ("route_ns", "load_ns", "call_ns", "export_ns", "cpu_ns", "budget_ns")})
    timing["predict"] = dict(batches=len(rows), frames=sum(r["n"] for r in rows),
        max_ns_per_frame=max(r["cpu_ns"]/r["n"] for r in rows),
        max_single_ns_per_frame=max(r["single_ns"]/r["n"] for r in rows),
        **{k: sum(r[k] for r in rows) for k in ("cpu_ns", "budget_ns", "single_ns")})
    summary = dict(plan=PLAN, steps=len(history), tests=len(rows), costs=timing, overall=overall)
    for name, txt in (("summary.json", json.dumps(summary, indent=2, sort_keys=True) + "\n"),
                      ("by_group.jsonl", "".join(dump(g) + "\n" for g in groups))):
        if save:
            (path / name).write_text(txt)
        else:
            require((path / name).read_text() == txt, f"summary mismatch: {name}")
    print("phase seen I S P S-P(gains/losses)")
    for r in overall:
        pair = r["pairs"]["S-P"]["all"]
        print(r["phase"], r["seen"], *(r["arms"][a]["all"]["correct"] for a in "ISP"),
              f"{pair['gained']}/{pair['lost']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("main", type=Path)
    parser.add_argument("result", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if not args.check:
        execute(args.main, args.result)
    verify(args.main, args.result, save=not args.check)
