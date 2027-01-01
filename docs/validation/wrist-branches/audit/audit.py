"""Read-only secondary audit of a completed I/S/F run. No simulator, pickle or eval imports."""
import argparse
import hashlib
import io
import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

for key in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "OMP_THREAD_LIMIT", "MKL_NUM_THREADS",
            "BLIS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[key] = "1"

import numpy as np

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "author"))
import policy  # Uses the reviewed local feature extractor and predictor, never archive code.

SEEDS = (104729, 130363, 155921, 181081, 206369)
TRAIN = (8,) * 6 + (1, 1, 2, 4, 8, 16)
PRIOR = dict(weights=[0., 10., -6.5, -4., -4., -4., -3.], poses=[], strength=0.)
SCALE = np.array([.45, 1.5, 1.1, 1.3, 1., 1., .8])


def check(ok, context):
    if not ok:
        raise ValueError(context)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def rows(root, name):
    return [json.loads(line) for line in (root / (name + ".jsonl")).read_text().splitlines()]


def read_artifact(root, entry, suffix):
    sha = entry["sha256"]
    check(len(sha) == 64 and all(x in "0123456789abcdef" for x in sha), "invalid digest")
    data = (root / "artifacts" / (sha + suffix)).read_bytes()
    check(digest(data) == sha and len(data) == entry["bytes"], sha)
    return data


def samples(root, entry):
    with np.load(io.BytesIO(read_artifact(root, entry, ".npz")), allow_pickle=False) as npz:
        return tuple(npz[k] for k in ("rgb", "opening", "label", "kind", "self"))


def training(root, inputs):
    # Same image features, rebuilt once for each local training batch.
    # No simulator calls, no state unpickling and no rerun of the branch search.
    history = {}
    for seed in SEEDS:
        for m in range(4):
            x, y = [], []
            for g, count in enumerate(TRAIN, 1):
                key = f"{seed}-train-{g}-{m + 4*(g > 6)}"
                rgb, opening, label, _, _ = samples(root, inputs[key])
                check(len(label) == count, key)
                for frame, op, target in zip(rgb, opening, label, strict=True):
                    obs, _ = policy._observe(frame, op)
                    x.append(obs[:, 4:])
                    y.append((target[0] >= 0) & (np.linalg.norm(obs[:, :2] - target, axis=1) <= 4))
                history[seed, m, g] = (np.concatenate(x), np.concatenate(y).astype(float))
    return history


def blend_weights(history, seed, elite, incoming):
    """Independently fit the three combination slots using the actual incoming bytes."""
    x, y = history
    gen = np.random.default_rng(seed)
    gen.random()                 # recalibration
    gen.normal(size=7)           # mutation
    gen.random()                 # mutation strength
    for packet in incoming:
        donor = packet["weights"] + .12 * (SCALE * gen.normal(size=7))
        portion = gen.uniform(.35, .85)
        center = (1 - portion) * np.array(elite) + portion * donor
        penalty = gen.uniform(.25, 1.2) / (SCALE ** 2)
        coeff = center.copy()
        for _ in range(5):
            p = 1 / (1 + np.exp(-np.clip(x @ coeff, -30, 30)))
            h = (x.T * (p * (1 - p))) @ x + np.diag(penalty)
            coeff -= np.linalg.solve(h, x.T @ (p - y) + penalty * (coeff - center))
        yield coeff, gen.uniform(10., 16.)


def branches(root, inputs):
    history = training(root, inputs)
    records, chosen, sources = {}, {}, {}
    selections, distinct, unique = defaultdict(Counter), Counter(), set()
    checked_mail = tied = 0
    for row in rows(root, "steps"):
        key, g, arm = row["id"], row["generation"], row["arm"]
        m, seed, log = row["machine"], row["seed"], row["log"]
        stage = arm + ("-old" if g <= 6 else "-new")
        prev_arm = "S" if (g, arm) == (7, "F") else arm
        prev = f"{seed}-{prev_arm}-{g-1}-{m}" if g > 1 else None
        check(key == f"{seed}-{arm}-{g}-{m}" and key not in records, key)
        check(log["generation"] == g and prev == row["prev"], key)
        check(row["prev_state"] == (records[prev]["state"] if prev else None), key)
        old = chosen[prev]["program"] if prev else PRIOR
        parents = [chosen[prev]["id"]] if prev else []
        train = f"{seed}-train-{g}-{m + 4*(g > 6)}"
        draw = int(digest(f"{seed}-step-{g}-{m}".encode())[:8], 16)
        check(row["input"] == train and row["input_sha256"] == inputs[train]["sha256"]
              and row["step_seed"] == draw, key)
        expected = [f"{seed}-S-{g-1}-{j}" for j in range(4) if arm == "S" and g > 1 and j != m]
        inbox = []
        for sender, entry in zip(expected, row["mail"], strict=True):
            check(entry == {"from": sender, **records[sender]["packet"]}, key)
            packet = json.loads(read_artifact(root, entry, ".bin"))
            check(packet == dict(id=chosen[sender]["id"], weights=chosen[sender]["program"]["weights"]),
                  (key, sender))
            inbox.append(packet)
        candidates = log["candidates"]
        origins = ["retained" if prev else "prior", "local_fit", "recalibrate", "portable", "mutate"]
        origins += ["peer_blend" if inbox else "explore"] * 3
        check([c["origin"] for c in candidates] == origins, key)
        check(candidates[0]["program"] == old and len({c["id"] for c in candidates}) == 8, key)
        for i, c in enumerate(candidates):
            ancestry = [] if i in (1, 3) else parents.copy()
            if i >= 5 and inbox:
                ancestry.append(inbox[i-5]["id"])
            body = json.dumps([g, draw, i, c["program"]], sort_keys=True, allow_nan=False)
            check(c["parents"] == ancestry and c["id"] == digest(body.encode())[:20], (key, i))
        blends = blend_weights(history[seed, m, g], draw, old["weights"], inbox)
        for idx, (coeff, strength) in enumerate(blends, 5):
            prog = candidates[idx]["program"]
            check(np.allclose(coeff, prog["weights"], atol=1e-12, rtol=0) and
                  strength == prog["strength"] and prog["poses"] == candidates[1]["program"]["poses"],
                  (key, idx))
            checked_mail += 1
        programs = {json.dumps(c["program"], sort_keys=True) for c in candidates}
        distinct[len(programs)] += 1
        unique.update(programs)
        scores = [c["score"] for c in candidates]
        check(np.isfinite(scores).all(), key)
        idx = int(np.argmax(scores))
        tied += int(scores.count(scores[idx]) > 1)
        winner = candidates[idx]
        check(log["selected"] == winner["id"], key)
        payload = read_artifact(root, row["packet"], ".bin")
        check(json.loads(payload) == dict(id=winner["id"], weights=winner["program"]["weights"]), key)
        if idx >= 5 and inbox:
            sources[key] = expected[idx-5]
        selections[stage][origins[idx]] += 1
        records[key], chosen[key] = row, winner
    expected = {f"{s}-{a}-{g}-{m}" for s in SEEDS for g in range(1, 13)
                for a in ("IS" if g <= 6 else "ISF") for m in range(4)}
    check(records.keys() == expected, "incomplete practice coverage")
    stats = dict(steps=len(records), candidates=sum(k * v for k, v in distinct.items()),
                 steps_by_distinct_programs=distinct, distinct_programs_overall=len(unique),
                 max_score_ties=tied, selected=selections, checked_mail=checked_mail,
                 direct_peer_selections=len(sources))
    return records, chosen, sources, stats


def classify(pred, label, own):
    p = np.asarray(pred, dtype=float)
    check(p.shape == label.shape == (128, 2) and np.isfinite(p).all(), "bad coordinates")
    silent = (p[:, 0] == -1) & (p[:, 1] == -1)
    missing = np.all(label == -1, axis=1)
    distance = np.hypot(p[:, 0] - label[:, 0], p[:, 1] - label[:, 1])
    correct = (missing & silent) | (~missing & ~silent & (distance <= 4))
    x, y = np.floor(p + .5).astype(int).T
    inside = (x >= 0) & (x < 64) & (y >= 0) & (y < 64)
    self_error = inside & own[np.arange(len(x)), y.clip(0, 63), x.clip(0, 63)] & ~correct
    return correct, self_error


def baseline(root, inputs):
    held = {}
    for s in SEEDS:
        for t in range(8):
            key = f"{s}-test-0-{t}"
            rgb, opening, label, kind, own = samples(root, inputs[key])
            check(np.array_equal(kind == 0, np.all(label >= 0, axis=1)) and
                  np.all(label[kind != 0] == -1), key)
            pred = policy.predict({"program": PRIOR}, rgb, opening)
            held[key] = (label, kind, own, pred, classify(pred, label, own))
    return held


def tally(kind, hits, self_error):
    return dict(n=len(hits), correct=int(hits.sum()), visible=int((kind == 0).sum()),
                visible_hits=int(hits[kind == 0].sum()), absent_hits=int(hits[kind != 0].sum()),
                self_error=int(self_error.sum()))


def paired(first, second):
    return dict(gained=int(np.sum(first & ~second)), lost=int(np.sum(~first & second)),
                both=int(np.sum(first & second)), neither=int(np.sum(~first & ~second)))


def observe(root, inputs, held, records):
    groups = defaultdict(dict)
    for row in rows(root, "tests"):
        g, m, seed, arm = (row[k] for k in ("generation", "machine", "seed", "arm"))
        phase, seen = row["phase"], row["seen"]
        source = "S" if arm == "F" and g == 6 else arm
        step = f"{seed}-{source}-{g}-{m}"
        tool = m + 4 * phase.endswith("new")
        key = f"{seed}-test-0-{tool}"
        group = groups[phase, seen, seed, m]
        check(row["step"] == step and records[step]["state"] == row["state"] and
              row["input"] == key and row["tool"] == tool and
              inputs[key]["sha256"] == row["input_sha256"] and arm not in group, row["id"])
        label, _, own, _, _ = held[key]
        group[arm] = (row, classify(row["pred"], label, own))
    return groups


def aggregate(groups, held, summary):
    totals = defaultdict(lambda: defaultdict(Counter))
    plan = [("old", 8*g) for g in range(1, 7)] + [
        ("new", n) for n in (0, 1, 2, 4, 8, 16, 32)] + [("retest-old", 32), ("retest-new", 32)]
    check(set(groups) == {(p, n, s, m) for p, n in plan for s in SEEDS for m in range(4)},
          "missing tests")
    for (phase, seen, seed, m), entries in groups.items():
        arms = "IS" if phase == "old" else "ISF"
        check(set(entries) == set(arms), (phase, seen, seed, m))
        key = entries["I"][0]["input"]
        _, kind, _, _, prior = held[key]
        marks = {arm: entries[arm][1] for arm in arms}
        marks["prior"] = prior
        parts = {arm: tally(kind, *result) for arm, result in marks.items()}
        for a, b in [("S", "I"), ("S", "F"), ("F", "I")] + [(a, "prior") for a in arms]:
            if b in marks and a in marks:
                parts[f"{a}-{b}"] = paired(marks[a][0], marks[b][0])
        if phase.startswith("retest"):
            start = ("old", 48) if phase == "retest-old" else ("new", 0)
            before = groups[*start, seed, m]
            for a in arms:
                parts[f"{a}-since_swap"] = paired(marks[a][0], before[a if a in before else "S"][1][0])
        buckets = [f"{phase}-{seen}"]
        if phase == "new" and seen <= 8:
            buckets.append("early")
        if (phase, seen) in (("old", 48), ("new", 8), ("new", 32)):
            buckets.append(f"{phase}-{seen}-tool-{entries['I'][0]['tool']}")
        for bucket in buckets:
            for name, values in parts.items():
                totals[bucket][name].update(values)
    for row in summary["overall"]:
        name = "early" if row["phase"] == "early" else f"{row['phase']}-{row['seen']}"
        tally_row = totals[name]
        for arm, values in row["arms"].items():
            actual = tally_row[arm]
            expected = dict(n=values["all"]["n"], correct=values["all"]["correct"],
                            visible=values["visible"]["n"], visible_hits=values["visible"]["correct"],
                            absent_hits=values["absent"]["correct"], self_error=values["all"]["self_error"])
            check(actual == expected, (name, arm, actual, expected))
        for pair, values in row["pairs"].items():
            check(tally_row[pair] == values["all"], (name, pair))
        for arm, values in row.get("since_swap", {}).items():
            check(tally_row[f"{arm}-since_swap"] == values["all"], (name, arm, "since_swap"))
    return totals


def differences(root, inputs, groups, held, chosen, sources):
    # All S-I disagreements in correctness on the new tools, plus old generation six.
    # Recheck just these predictions from JSON program records. Never load model pickles.
    cases = []
    for (phase, seen, seed, m), entries in sorted(groups.items()):
        if phase != "new" and (phase, seen) != ("old", 48):
            continue
        ix = np.flatnonzero(entries["S"][1][0] != entries["I"][1][0])
        if not len(ix):
            continue
        row = entries["S"][0]
        key = row["input"]
        rgb, opening, label, kind, _ = samples(root, inputs[key])
        for i in ix:
            case = dict(seed=seed, tool=row["tool"], phase=phase, seen=seen, index0=int(i),
                        label=label[i].tolist(), kind=int(kind[i]), batch_sha256=inputs[key]["sha256"],
                        image_sha256=digest(rgb[i].tobytes()), prior=held[key][3][i].tolist())
            for arm, (test, (hit, self_error)) in entries.items():
                step = test["step"]
                selected = chosen[step]
                pred = policy.predict({"program": selected["program"]}, rgb[i:i+1], opening[i:i+1])[0]
                check(np.array_equal(pred, test["pred"][i]), (test["id"], i))
                case[arm] = dict(step=step, id=selected["id"], origin=selected["origin"],
                                 sender=sources.get(step), pred=pred.tolist(),
                                 hit=bool(hit[i]), self_error=bool(self_error[i]))
            cases.append(case)
    return cases


def audit(root):
    manifest = json.loads((root / "manifest.json").read_text())
    check(set(manifest["records"]) == {"inputs.jsonl", "steps.jsonl", "tests.jsonl"}, "incomplete run")
    for name, sha in manifest["records"].items():
        check(digest((root / name).read_bytes()) == sha, name)
    check(digest((HERE / "author/policy.py").read_bytes()) == manifest["source"]["author/policy.py"],
          "local policy differs from original")
    inputs = {r["id"]: r for r in rows(root, "inputs")}
    records, chosen, sources, stats = branches(root, inputs)
    held = baseline(root, inputs)
    groups = observe(root, inputs, held, records)
    check(len(inputs) == 280 and len(held) == 40 and sum(map(len, groups.values())) == 780, "coverage")
    totals = aggregate(groups, held, json.loads((root / "summary.json").read_text()))
    cases = differences(root, inputs, groups, held, chosen, sources)
    return dict(records=manifest["records"], branches=stats, totals=totals, differences=cases)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--multi", action="store_true", help="supplemental four-pad experiment")
    parser.add_argument("result", type=Path)
    args = parser.parse_args()
    if args.multi:
        SEEDS = tuple(s + 1000000 for s in SEEDS)
    print(json.dumps(audit(args.result), indent=2, allow_nan=False))
