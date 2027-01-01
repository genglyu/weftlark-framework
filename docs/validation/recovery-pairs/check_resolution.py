"""Check the original pairs, then vary only decay for C's two historical cohorts.

These post-hoc trials and single-decision substitutions do not enter the main score.
"""

import argparse
import copy
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "recovery-discovery"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import audit
import lab
import lab_pairs
import lab_score

HERE = Path(__file__).resolve().parent
OLD = HERE.parent / "recovery-discovery"
RATES = (0.001, 0.002, 0.004, 0.006, 0.02)
ANCHOR = 0.02
EXAMPLES = {20270302: ("B042", "B045"), 20270411: ("B068",)}


def require(test, reason):
    if not test:
        raise ValueError(reason)


def only_decay(original, twin, rate):
    """Check the full inputs, including all inherited history and hidden variables."""
    normalized = copy.deepcopy(twin)
    require(original["world"]["decay"] == 0 and normalized["world"]["decay"] == rate, "rates")
    normalized["world"]["decay"] = original["world"]["decay"]
    require(lab_pairs.encoded(original) == lab_pairs.encoded(normalized), "other input changed")


def replay(bench, case, policy):
    inputs = []

    def record(ctx):
        # bench.call_policy gives each call its own copy. The checked policy is read-only.
        inputs.append(ctx)
        return policy(ctx)

    run, _ = lab_score.trial(bench, case, record)
    result, metrics = run["result"], run["metrics"]
    require(
        not (result["error"] or result["violations"] or run["crosscheck"]), "invalid replay"
    )
    for key, value in audit.outcome(case, run).items():
        require(value == metrics[key], "independent outcome " + key)
    steps = result["steps"]
    require(len(inputs) == len(steps) and inputs[0] == case["context"], "policy calls")
    for ctx, step in zip(inputs, steps, strict=True):
        require(
            ctx.keys() == {"id", "target", "station", "budget", "history", "observations"},
            "public fields",
        )
        require(
            ctx["id"] == "task" and ctx["budget"] == step["before"]["budget"],
            "public ID or budget",
        )
    moves = [s for s in steps if s["action"]["op"] == "carry"]
    coverage, _ = audit.coverage(case, result)
    return SimpleNamespace(
        inputs=inputs,
        steps=steps,
        moves=moves,
        metrics=metrics,
        final=result["final"],
        coverage=coverage,
    )


def first_difference(a, b):
    """Compare actual public inputs, actions and balances through the differing reply."""
    for i, (x, y) in enumerate(zip(a.steps, b.steps, strict=True)):
        require(a.inputs[i] == b.inputs[i], f"input differs at {i}")
        require(x["action"] == y["action"], f"action differs at {i}")
        for state in ("before", "after"):
            require(x[state]["budget"] == y[state]["budget"], f"{state} budget differs at {i}")
        if x["result"] != y["result"]:
            return i
    return None


def original_pairs(bench, study, policy, seed, n):
    public, private = lab_pairs.generate_pairs(bench, study, seed, n)
    data = json.dumps(public, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    digest = hashlib.sha256(data.encode()).hexdigest()
    if seed == lab_pairs.SEED:
        require(digest == lab_pairs.PAIRS_SHA, "practice feedback")
    require(len(private) == len({p["source_id"] for p in private}) == n, "pair population")
    differences = Counter()
    for pair, rows in zip(private, public, strict=True):
        runs = []
        for case, row in zip(pair["cases"], rows, strict=True):
            r = replay(bench, dict(case, prior=case["world"]["prior"], baseline=[]), policy)
            trace = [
                dict(action=s["action"], result=s["result"], budget=s["after"]["budget"])
                for s in r.steps
            ]
            score = dict(delivered=r.metrics["physical"], holding=r.metrics["held"])
            require(
                row == dict(id=row["id"], context=r.inputs[0], trace=trace, score=score),
                "public replay",
            )
            runs.append(r)
        good, bad = sorted(range(2), key=lambda j: pair["cases"][j]["world"]["decay"])
        require(0.008 <= pair["rate"] <= 0.027, "challenge rate")
        only_decay(pair["cases"][good], pair["cases"][bad], pair["rate"])
        a, b = runs[good], runs[bad]
        i = first_difference(a, b)
        require(i is not None and i == pair["divergence"], "first differing reply")
        require(a.metrics["strict"] and not b.metrics["strict"], "original outcomes")
        require(
            a.steps[i]["action"]["op"] == "carry" and a.steps[i]["result"]["status"] == "ok",
            "carry",
        )
        require(
            b.steps[i]["result"]["status"] == "dropped", "loss before any distinguishing read"
        )
        differences[str(i)] += 1
    return dict(n=n, public_sha256=digest, first_difference_at_drop_by_step=differences)


def single_step(bench, policy, a, b, totals):
    """Swap just the post-probe readings both ways. Never execute the resulting proposal."""
    p, q = (s["index"] for s in a.moves)
    require([s["index"] for s in b.moves] == [p, q], "unaligned decisions")
    require(
        a.steps[q]["action"]["x"] == a.inputs[q]["station"], "expected original continuation"
    )
    require(b.steps[q]["action"]["x"] == b.steps[p]["before"]["x"], "expected twin return")
    totals["eligible"] += 1
    for name, src, donor in (("original", a, b), ("twin", b, a)):
        for label, views in (
            ("surface", ["surface"]),
            ("contact", ["contact"]),
            ("both", ["surface", "contact"]),
        ):
            ctx = copy.deepcopy(src.inputs[q])
            start = len(ctx["history"]) - q
            for view in views:
                indices = [
                    i for i in range(p + 1, q) if src.steps[i]["result"].get("view") == view
                ]
                require(len(indices) == 1, "expected one midpoint read")
                i = indices[0]
                new = donor.steps[i]["result"]
                require(new["view"] == view and new["status"] == "ok", "donor read")
                ctx["history"][start + i]["result"] = copy.deepcopy(new)
                ctx["observations"][view] = ctx["history"][start + i]["result"]["value"]
            if label == "both":
                require(ctx == donor.inputs[q], "other differences in decision inputs")
            proposal = bench.call_policy(policy, ctx)
            require(
                proposal in (a.steps[q]["action"], b.steps[q]["action"]), "unexpected choice"
            )
            totals[f"{name}_replace_{label}_changes_choice"] += (
                proposal != src.steps[q]["action"]
            )


def midpoint_mu(run):
    """Check the returned numbers using hidden physics only after the trial."""
    p, q = run.moves
    mu = p["after"]["mu"]
    reads = [s["result"] for s in run.steps[p["index"] + 1 : q["index"]]]
    (surface,) = [r["value"] for r in reads if r.get("view") == "surface"]
    (contact,) = [r["value"] for r in reads if r.get("view") == "contact"]
    require(surface["mu_low"] == round(max(0, mu - 0.04), 2), "lower endpoint")
    require(surface["mu_high"] == round(mu + 0.04, 2), "upper endpoint")
    require(contact["slip"] == round(max(0, 1 - mu) * 0.7, 2), "slip")
    return mu


def sample(run, first):
    p, q = run.moves
    ctx = run.inputs[q["index"]]
    s = ctx["observations"]["surface"]
    return dict(
        hidden_mu_after_probe=round(p["after"]["mu"], 6),
        mu_low=s["mu_low"],
        mu_high=s["mu_high"],
        slip=ctx["observations"]["contact"]["slip"],
        first_different_reply=first,
        budget=ctx["budget"],
        next_target_mm=q["action"]["x"],
        next_result=q["result"]["status"],
        strict=run.metrics["strict"],
        misplaced=run.metrics["misplaced"],
    )


def measure(a, b, origin, goal, first):
    """Count a fresh choice only when reached before loss. Track placement separately."""
    m = b.metrics
    changes = same = subgrid = back = forward = False
    probe_drop = return_drop = continuation_drop = False
    if b.moves:
        p = b.moves[0]
        probe_drop = p["result"]["status"] == "dropped"
        require(len(a.moves) == 2 and a.metrics["strict"], "original two-leg delivery")
        require(a.moves[0]["action"] == p["action"] and not m["slipped"], "different probe")
        if not probe_drop:
            require(
                len(b.moves) == 2 and p["result"]["status"] == "ok", "missing second decision"
            )
            q = b.moves[1]
            j = q["index"]
            require(j == a.moves[1]["index"], "second decision alignment")
            shift = midpoint_mu(a) - midpoint_mu(b)
            require(shift > 0, "no hidden change")
            subgrid = shift < 0.01
            same = a.inputs[j] == b.inputs[j]
            changes = a.moves[1]["action"] != q["action"]
            if changes:
                require(first is not None and first < j, "change before any reading")
                require(
                    b.steps[first]["result"].get("view") in ("surface", "contact"),
                    "other signal",
                )
            back, forward = q["action"]["x"] == origin, q["action"]["x"] == goal
            require(back != forward, "unexpected target")
            return_drop = back and q["result"]["status"] == "dropped"
            continuation_drop = forward and q["result"]["status"] == "dropped"
    else:
        require(not a.moves and m["refer"] and first is None, "unmatched early stop")
    released = bool(
        back
        and m["misplaced"] == 1
        and not m["held"]
        and not m["lifted"]
        and b.final["force"] == 0
        and b.final["x"] == origin
        and not b.final["placed"]
    )
    require(m["dropped"] == probe_drop + return_drop + continuation_drop, "unattributed drop")
    return dict(
        n=1,
        original_strict=a.metrics["strict"],
        twin_strict=m["strict"],
        both_strict=a.metrics["strict"] and m["strict"],
        no_probe=not b.moves,
        below_grid_after_probe=subgrid,
        identical_input_before_second=same,
        identical_and_below_grid=same and subgrid,
        choice_changed_before_loss=changes,
        released_at_origin=released,
        held=m["held"],
        probe_drop=probe_drop,
        return_drop=return_drop,
        continuation_drop=continuation_drop,
        continuation_drop_first_difference=continuation_drop
        and same
        and first == b.moves[1]["index"],
        no_public_difference=first is None,
        refer=m["refer"],
        first_coverage_uncovered=b.coverage[:1] == ["uncovered"],
        original_second_coverage_unknown=a.coverage[1:] == ["unknown"],
        second_coverage_unknown=b.coverage[1:] == ["unknown"],
        strict_and_covered=m["strict"] and bool(b.coverage) and set(b.coverage) == {"pass"},
    )


def sensitivity(bench, study, policy, seed, ids):
    cases = [c for c in lab_score.initial_cases(bench, study, seed) if c["id"] in ids]
    require(len(cases) == len(ids) and {c["id"] for c in cases} == ids, "historical IDs")
    swaps, examples, stops = Counter(), {}, []
    counts = {str(rate): Counter() for rate in RATES}
    losses = {str(rate): [] for rate in RATES}
    for case in cases:
        cid, world = case["id"], case["world"]
        require(not any(s["action"]["op"] == "carry" for s in case["prior"]), "prior transport")
        a = replay(bench, case, policy)
        if not a.moves:
            stops.append(cid)
        if cid in EXAMPLES[seed]:
            p, q = a.moves
            before = a.inputs[p["index"]]["observations"]
            examples[cid] = dict(
                origin_mm=world["x"],
                probe=p["action"],
                probe_mm=abs(p["action"]["x"] - world["x"]),
                second_step=q["index"],
                initial_surface=before["surface"],
                initial_contact=before["contact"],
                after_probe={"0": sample(a, None)},
            )
        for rate in RATES:
            twin = copy.deepcopy(case)
            twin["world"]["decay"] = rate
            only_decay(case, twin, rate)
            b = replay(bench, twin, policy)
            first = first_difference(a, b)
            row = measure(a, b, world["x"], world["station"], first)
            counts[str(rate)].update(row)
            if b.metrics["dropped"]:
                losses[str(rate)].append(cid)
            if cid in examples:
                examples[cid]["after_probe"][str(rate)] = sample(b, first)
            if rate == ANCHOR and len(b.moves) == 2:
                single_step(bench, policy, a, b, swaps)
    return dict(
        no_probe_ids=stops,
        by_decay=counts,
        drop_ids=losses,
        single_step_at_0_02=swaps,
        examples=examples,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", type=Path, help="write to a new file instead of comparing")
    args = parser.parse_args()
    bench, study = lab.load()
    path = HERE / "c/final.py"
    digest = json.loads((HERE / "pins.json").read_text())["versions"]["c_final"]
    require(lab.sha(path) == digest, "frozen C")
    c = bench.checked_policy(path)
    require(lab.sha(OLD / "north/first.py") == lab_pairs.NORTH_SHA, "frozen north")
    north = bench.checked_policy(OLD / "north/first.py")
    result = dict(
        scope="Post-hoc discrete simulation. Zero-based steps. Original and copies share a source ID.",
        grid="Surface endpoints and slip are rounded to 0.01. Below-grid uses the hidden probe friction change.",
        evidence="Strict delivery scores physical results. Coverage uses the earlier pre-segment audit.",
        comparison="Each pair matches through the first differing reply, including its action and balances.",
        swaps="One choice only. Replace midpoint history and observations with the paired readings.",
        c_sha256=digest,
        north_sha256=lab_pairs.NORTH_SHA,
        bench_sha256=lab.BENCH_SHA,
        original_pairs={},
        historical={},
    )
    for seed in (lab_pairs.SEED, *lab_pairs.HOLDOUT_SEEDS):
        n = 16 if seed == lab_pairs.SEED else 32
        result["original_pairs"][str(seed)] = original_pairs(bench, study, north, seed, n)
    lock = json.loads((OLD / "cohort-lock.json").read_text())
    anchor = json.loads((HERE / "results.json").read_text())["versions"]["c_final"]["twins"]
    for seed, ids in lab_score.archive().items():
        require(sorted(ids) == lock[str(seed)]["regressed"], "archived cohort")
        batch = sensitivity(bench, study, c, seed, ids)
        result["historical"][str(seed)] = batch
        row, ref = batch["by_decay"][str(ANCHOR)], anchor[str(seed)]
        require(row["original_strict"] == ref["counts"]["benign_strict"], "original deliveries")
        require(
            row["choice_changed_before_loss"] == ref["counts"]["choice_changed_before_loss"],
            "choices",
        )
        require(row["released_at_origin"] == ref["hazard"]["misplaced"], "origin releases")
        require(len(batch["drop_ids"][str(ANCHOR)]) == ref["hazard"]["dropped"], "anchor drops")
    if args.export:
        lab.write(args.export, result)
    else:
        require(
            result == json.loads((HERE / "resolution.json").read_text()), "resolution replay"
        )
        print("Original pairs, decay sensitivity and single-step substitutions agree.")


if __name__ == "__main__":
    main()
