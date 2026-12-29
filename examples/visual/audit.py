"""Re-run physics, validate proposals offline and report denominators."""

import argparse
import json
import math
from collections import Counter
from pathlib import Path

from weftlark.lock import Archive, parse, require

from . import aim, probe, replay, study


def audit_trial(store, row):
    record, decisions = replay.verify(store, row)
    sources = parse(store.read(row["source"]))
    method = row["method"]
    require(
        method == sources["method"]
        and store.read(sources["experiment"]) == Path(study.__file__).read_bytes(),
        "wrong_producer",
    )
    for name, module in (("aim", aim), ("identify", probe)):
        if name in sources:
            require(
                store.read(sources[name]) == Path(module.__file__).read_bytes(),
                "changed_advisor",
            )
    if "trace" in sources:
        saved = parse(store.read(sources["trace"]))
        require(
            saved["row"]["seed"] == row["seed"] and saved["row"]["pin"] != row["pin"],
            "wrong_reference",
        )
        old = [parse(store.read(f["reply"])) for f in saved["frames"]]
        if method == "script":
            require(
                len(decisions) == len(old) and not saved["row"]["moved"], "truncated_script"
            )
    agent = probe.Identify()
    images = []
    for i, f in enumerate(record["frames"]):
        view = f["view"]
        images.append(view["rgb"])
        png = store.read(view["rgb"])
        reply = parse(store.read(f["reply"])) if f["reply"] else None
        if method == "identify":
            require(agent(view, png) == reply, "wrong_identification")
        elif method == "recorded" and i == 0:
            require(
                reply == dict(frame=view["frame"], delta_mrad=[340, 160], finish=False),
                "wrong_initial_step",
            )
        elif method in {"visual", "recorded"}:
            require(aim.propose(view, png)[0] == reply, "wrong_feedback")
        elif method == "script":
            require(old[i] | dict(frame=view["frame"]) == reply, "wrong_script")
        elif method == "foreign":
            require(
                reply == old[0] and images[0] == saved["frames"][0]["view"]["rgb"],
                "wrong_foreign_test",
            )
    require(
        row["sign"] == agent.sign and row["observed_mrad"] == agent.observed_mrad,
        "wrong_sign_log",
    )
    return images, [r["delta_mrad"] for r in decisions]


def prediction_error(store, row):
    """Reconstruct what the uncalibrated geometric model predicts, after the trial."""
    frames = parse(store.read(row["evidence"]))["frames"]
    view = frames[0]["view"]
    decision, predicted = aim.propose(view, store.read(view["rgb"]))
    require(decision == parse(store.read(frames[0]["reply"])), "wrong_first_action")
    tip = aim.markers(store.read(frames[1]["view"]["rgb"]))[2]
    return round(math.dist(predicted["next_tip_px"], (tip.real, -tip.imag)), 3)


def audit(path):
    store = Archive(path / "objects")
    rows = [parse(line) for line in (path / "trials.jsonl").read_bytes().splitlines()]
    require(
        len({row["pin"] for row in rows}) == len({row["run"] for row in rows}) == len(rows),
        "duplicate_run",
    )
    results = {}
    tests = {}
    groups = {}
    varied = {}
    for row in rows:
        images, actions = audit_trial(store, row)
        seed = row["seed"]
        if seed == study.ORIGINAL:
            require(
                row["method"] == "recorded" and row["result"] == "success",
                "reproduction_failed",
            )
            results["recorded"] = dict(seed=seed, actions=actions, tail=row["tail"])
        elif seed == study.PILOT:
            name = row["condition"] if row["method"] == "identify" else row["method"]
            tests[name] = [row["commands"], row["result"], row["asks"]]
        else:
            name = row["method"] + "_" + (row["condition"] if row["moved"] else "fixed")
            changed = seed in study.VARIED
            require(
                row["fixture_seed"] == (seed + 1_000_000 if changed else None), "wrong_fixture"
            )
            group = (varied if changed else groups).setdefault(name, {})
            require(seed not in group, "duplicate_pair")
            group[seed] = (row, images, actions)
    checks = {
        "stale": [1, "unknown", ["wrong_frame"]],
        "foreign": [0, "unknown", ["wrong_frame"]],
        "stalled": [1, "unknown", ["observe_again"]],
        "unmarked": [0, "unknown", ["observe_again"]],
        "silent": [0, "unknown", ["no_reply"]],
        "excess": [0, "unknown", ["invalid_delta"]],
        "declare": [4, "failure", []],
        "visual": [8, "success", []],
    }
    require(
        tests == checks
        and "recorded" in results
        and len(rows) == 6 * len(study.SEEDS) + 1 + len(checks) + 4 * len(study.VARIED),
        "wrong_controls",
    )
    require(
        set(groups)
        == {
            "visual_fixed",
            "script_normal",
            "visual_normal",
            "identify_normal",
            "visual_reversed",
            "identify_reversed",
        },
        "wrong_groups",
    )
    require(set(varied) == set(groups) - {"visual_fixed", "script_normal"}, "wrong_varied")
    for seed in study.SEEDS:
        pair = {name: g[seed] for name, g in groups.items()}
        require(len({images[0] for _, images, _ in pair.values()}) == 1, "different_first_view")
        static = pair["visual_fixed"]
        script = pair["script_normal"]
        visual = pair["visual_normal"]
        require(
            static[2] == script[2]
            and script[2][:2] == visual[2][:2]
            and static[1][:2] == script[1][:2] == visual[1][:2]
            and static[1][2] != script[1][2] == visual[1][2],
            "unmatched_reference",
        )
    for seed in (*study.SEEDS, *study.VARIED):
        which = varied if seed in study.VARIED else groups
        pair = {name: g[seed] for name, g in which.items()}
        require(len({images[0] for _, images, _ in pair.values()}) == 1, "different_first_view")
        require(
            pair["visual_normal"][2][0] == pair["visual_reversed"][2][0],
            "different_first_action",
        )
        for mode, sign in (("normal", 1), ("reversed", -1)):
            identified = pair["identify_" + mode]
            require(
                identified[0]["sign"] == sign and identified[2][0] == [100, 0], "missed_sign"
            )
    return results | dict(
        episodes=len(rows),
        frames=sum(t["commands"] + len(t["asks"]) for t in rows),
        commands=sum(t["commands"] for t in rows),
        seeds=list(study.SEEDS),
        groups=statistics(store, groups),
        varied_seeds=list(study.VARIED),
        varied=statistics(store, varied),
        controls=tests,
    )


def statistics(store, groups):
    stats = {}
    for name, group in sorted(groups.items()):
        records = [t[0] for t in group.values()]
        outcomes = Counter(r["result"] for r in records)
        obs = [round(r["observed_mrad"], 3) for r in records if r["observed_mrad"] is not None]
        errors = [s["error_mm"] for r in records if r["result"] == "success" for s in r["tail"]]
        stats[name] = dict(
            episodes=len(records),
            outcomes=dict(outcomes),
            asks=sum(bool(r["asks"]) for r in records),
            commands=sum(r["commands"] for r in records),
            probe_mrad_range=[min(obs), max(obs)] if obs else None,
            max_accepted_mm=round(max(errors), 4) if errors else None,
        )
        if name in {"visual_normal", "visual_reversed"}:
            residuals = {r["seed"]: prediction_error(store, r) for r in records}
            stats[name]["first_error_px"] = [min(residuals.values()), max(residuals.values())]
            if name == "visual_reversed":
                stats[name]["accepted_first_errors_px"] = {
                    str(r["seed"]): residuals[r["seed"]]
                    for r in records
                    if r["result"] == "success"
                }
    return stats


def compare(actual, reference):
    """Regress counts and decisions independently of subpixel renderer differences."""
    for key in ("episodes", "seeds", "varied_seeds", "controls"):
        require(actual[key] == reference[key], "different_" + key)
    for section in ("groups", "varied"):
        for name, baseline in reference[section].items():
            for field in ("episodes", "outcomes", "asks"):
                require(
                    actual[section][name][field] == baseline[field],
                    f"different_{section}_{name}_{field}",
                )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--compare", type=Path)
    args = parser.parse_args()
    report = audit(args.directory)
    print(json.dumps(report, sort_keys=True, indent=2))
    if args.compare:
        compare(report, parse(args.compare.read_bytes()))
