"""Audit a fixed Astra-hand snapshot and apply separate synthetic timing checks.

Read only the published tables. The recorded tasks keep their original evidence.
No physics, learning, new delegations, or retrospective device receipts.
"""

import argparse
import csv
import io
import json
import subprocess
from collections import Counter
from pathlib import Path

from weftlark.lock import canonical, digest, parse, require
from weftlark.sampling import check

from . import default_adapter

HAND = "6a95ac857c041f40cb310d4553a8762cc5bd59eb"
ROOT = Path(__file__).resolve().parents[1]
MS = 1_000_000


class Archive:
    def __init__(self, repo):
        self.repo = repo
        self.files = {}

    def read(self, path):
        data = subprocess.check_output(
            ["git", "-C", str(self.repo), "show", f"{HAND}:reports/{path}"]
        )
        self.files[path] = digest(data)
        return data.decode("utf-8")

    def csv(self, path):
        return list(csv.DictReader(io.StringIO(self.read(f"pen/{path}.csv"))))


def unique(rows, key, count):
    data = {}
    for row in rows:
        require(row[key] not in data, "duplicate_case")
        data[row[key]] = row
    require(len(data) == count, "wrong_denominator")
    return data


def bit(value):
    require(value in ("0", "1"), "unknown_flag")
    return int(value)


def confusion(pairs):
    tally = Counter(pairs)
    return dict(
        matched=tally[1, 1],
        missed=tally[1, 0],
        false_release=tally[0, 1],
        neither=tally[0, 0],
        protocol_outcome="unknown",
    )


def handover(archive):
    desk = unique((r for r in archive.csv("episodes") if r["run"] == "sweep/sensor"), "id", 192)
    coins = unique(
        map(parse, archive.read("skills/cycles_brake_fusion_oriented.jsonl").splitlines()),
        "id",
        32,
    )
    for row in desk.values():
        require(
            bit(row["confirmed"]) == bit(row["success"]) * bit(row["sensor_stop"]),
            "bad_confirmation",
        )
        require(not bit(row["success"]) or bit(row["full_safe"]), "prior_violation")
    for r in coins.values():
        stages = [
            r["pickup_passed"],
            r["handoff_passed"],
            r["third"]["start_passed"],
            r["score"]["passed"],
        ]
        require(
            all(type(v) is bool for v in stages) and stages == sorted(stages, reverse=True),
            "stage_order",
        )
    bad, coin_error = desk["0"], coins["slippery_coin_04"]
    require(
        bit(bad["sensor_stop"]) and not bit(bad["full_safe"]) and bad["first_violation_ms"],
        "missing_desk_case",
    )
    require(
        coin_error["outcome"] == "confirmed"
        and "prior_handoff_off_target" in coin_error["score"]["failures"],
        "missing_coin_case",
    )
    return dict(
        desk=confusion((bit(r["success"]), bit(r["sensor_stop"])) for r in desk.values()),
        coin=confusion(
            (r["score"]["passed"], r["outcome"] == "confirmed") for r in coins.values()
        ),
        examples={
            "desk/0": bad["violations"],
            "coin/slippery_coin_04": coin_error["score"]["failures"],
        },
    )


def select(rows, policy, n, **match):
    cohort = unique(
        (r for r in rows if r["policy"] == policy and all(r[k] == v for k, v in match.items())),
        "seed",
        n,
    )
    for r in cohort.values():
        require(
            bit(r["passed"]) == all(bit(r[k]) for k in ("safe", "turn", "solo", "stable")),
            "wrong_score",
        )
    return cohort


def paired(old, new):
    require(old.keys() == new.keys(), "unmatched_cases")
    for k, r in old.items():
        require(
            all(r[x] == new[k][x] for x in ("seed", "group", "substeps")),
            "unmatched_conditions",
        )
        if "mode" in r:
            require(r["mode"] == new[k]["mode"], "unmatched_encoder")
    gains = [k for k in old if bit(new[k]["passed"]) > bit(old[k]["passed"])]
    losses = [k for k in old if bit(new[k]["passed"]) < bit(old[k]["passed"])]
    return dict(
        n=len(old),
        before=sum(bit(r["passed"]) for r in old.values()),
        after=sum(bit(r["passed"]) for r in new.values()),
        gains=len(gains),
        losses=len(losses),
        loss_seeds=sorted(map(int, losses)),
        both_failed=sum(not (bit(old[k]["passed"]) or bit(new[k]["passed"])) for k in old),
        frames=sum(bit(r["frames"]) for r in new.values()),
    )


def single_frame(archive):
    rows = archive.csv("thumb_once/trials")

    def cohort(name):
        return select(rows, name, 128, group="draft", substeps="1")

    baseline = cohort("C")
    out = {
        name: paired(cohort(name), baseline) for name in ("A", "fixed", "timing", "shuffled")
    }
    out["offset_one_pixel"] = next(
        int(r["passed"])
        for r in archive.csv("thumb_once/bias")
        if (r["group"], r["dx"], r["dy"]) == ("draft", "0", "1")
    )
    return out


def feedback(archive):
    pairs = archive.csv("thumb_attention/pairs")
    base = select(archive.csv("thumb_reliable/confirm/reference"), "C", 768)
    live = archive.csv("thumb_reliable/confirm/live")
    out = {"band": paired(select(pairs, "C", 1536), select(pairs, "band", 1536))}
    for mode in ("both", "fastwalk"):
        selected = select(live, "adaptive", 768, mode=mode)
        result = paired(base, selected)
        result["missed_without_frame"] = [
            s for s in result["loss_seeds"] if selected[str(s)]["frames"] == "0"
        ]
        out[mode] = result
    return out


def time_case(shot, delay, response):
    """One synthetic opportunity, with explicitly assumed availability and quality."""
    data = parse((ROOT / "protocol/profiles/execution/sampling-v1-cases.json").read_bytes())["sample"]
    i, f = data["intent"], data["frame"]
    # Keep the assumptions independent of future changes to the fixture.
    data["now_ns"] = str(370 * MS)
    i.update(decide_by_ns=data["now_ns"], effect_by_ns=str(376 * MS))
    i.update(
        run=f"model.t{shot}.d{delay}.r{response}",
        opened_ns=str(shot * MS),
        ttl_ns=str(25 * MS),
        response_ns=str(response * MS),
    )
    data["current"] = digest(canonical(i))
    data["used"] = False
    available = (shot + delay) * MS
    arrival = str(available) if available <= int(data["now_ns"]) else None
    f.update(
        intent=data["current"],
        sampled_ns=i["opened_ns"],
        arrived_ns=arrival,
        ready_ns=arrival,
        quality="pass" if arrival else "unknown",
    )
    return canonical(data)


def time_table(native):
    """Evaluate just the timing assumptions. Do not mint past observation records."""
    params = [(t, d, r) for t in (350, 360) for d in (10, 15, 25) for r in (6, 7)]
    lines = [time_case(*p) for p in params]
    out = subprocess.check_output([native], input=b"\n".join(lines) + b"\n").splitlines()
    table = {}
    for p, row, result in zip(params, lines, out, strict=True):
        reply = check(row)
        require(reply == parse(result) and reply["error"] is None, "timing_disagreement")
        table[p] = reply["reason"] or reply["state"]
    return table


def timing(archive, native):
    live = archive.csv("thumb_timing/live")
    controls = archive.csv("thumb_timing/controls")
    prefix = unique(archive.csv("thumb_timing/prefix"), "seed", 1152)
    timed = select(live, "timed", 1152)
    fixed = select(live, "fixed350", 1152)
    blind = select(live, "blind", 1152)
    result = dict(
        vs_fixed=paired(fixed, timed),
        vs_blind=paired(blind, timed),
        vs_clean_servo=paired(select(controls, "outer_timed", 1152), timed),
    )
    require(prefix.keys() == timed.keys(), "unmatched_prefix")
    for k, r in timed.items():
        require(
            all(prefix[k][x] == r[x] for x in ("group", "substeps", "mode")), "wrong_prefix"
        )
        require(
            int(r["shot"]) in (-1, 350, 360) and bit(r["frames"]) == (r["shot"] != "-1"),
            "unknown_opportunity",
        )
        if not bit(r["frames"]):
            require(
                r["action"] == blind[k]["action"] and r["passed"] == blind[k]["passed"],
                "different_fallback",
            )
    early = [timed[k] for k, r in prefix.items() if bit(r["failed_before_catch"])]
    require(all(not bit(r["passed"]) for r in early), "lost_history")
    result["prior_violations"] = dict(
        count=len(early), skipped=sum(r["shot"] == "-1" for r in early)
    )
    result["shots_ms"] = dict(Counter(r["shot"] for r in timed.values()))
    table = time_table(native)
    modeled = []
    for delay, response in ((10, 6), (15, 6), (25, 6), (10, 7)):
        states = Counter()
        passed = 0
        for k, r in timed.items():
            t = int(r["shot"])
            status = "skipped" if t < 0 else table[t, delay, response]
            states[status] += 1
            passed += bit((r if status == "available" else blind[k])["passed"])
        # The 7 ms case could also make a fallback too late. Do not score it.
        modeled.append(
            dict(
                delay_ms=delay,
                response_ms=response,
                states=dict(states),
                paired_replay_passed=passed if response == 6 else None,
            )
        )
    result["modeled"] = modeled
    return result


def reviews(archive):
    trials = select(archive.csv("thumb_probe/shifted"), "shifted", 768, stress="normal")
    absent = archive.csv("thumb_probe/absence")
    cohorts = {"normal": trials}
    for stress in ("absent", "conflict"):
        for policy in ("shifted", "recheck"):
            selected = select(absent, policy, 48, stress=stress)
            require(
                all(bit(r["safe"]) and not bit(r["launched"]) for r in selected.values()),
                "missing_support",
            )
            cohorts[f"{stress}.{policy}"] = selected
    out = {}
    for label, cohort in cohorts.items():
        rows = cohort.values()
        advice = Counter()
        for r in rows:
            ask = int(r["ask"])
            if ask >= 0:
                require(
                    bit(r["frames"])
                    and int(r["shot"]) == ask
                    and int(r["resume"]) == ask + 11
                    and int(r["held_ms"]) == 11
                    and int(r["writes"]) == 1139,
                    "bad_review",
                )
                advice[r["advice"]] += 1
            else:
                require(
                    not bit(r["frames"]) and r["resume"] == "-1" and r["advice"] == "",
                    "unexpected_review",
                )
        out[label] = dict(
            n=len(rows),
            asks=sum(advice.values()),
            advice=dict(advice),
            launched=sum(bit(r["launched"]) for r in rows),
            passed=sum(bit(r["passed"]) for r in rows),
        )
    return out


def fresh(archive):
    """Compare a supervisor hint with the later, local five-reading decision."""
    rows = archive.csv("thumb_probe/fresh")
    out = {}
    # The original 'miss' intervention used a penetrating initial pose.
    for stress in ("mute96", "mute104", "mute107", "mute125", "heavy", "lightweight"):
        old = select(rows, "shifted", 48, stress=stress)
        new = select(rows, "recheck", 48, stress=stress)
        comparison = paired(old, new)
        for k, r in new.items():
            require(
                all(
                    (v["ask"], v["shot"], v["resume"], v["writes"], v["closed"])
                    == ("90", "90", "101", "1139", "1")
                    for v in (old[k], r)
                ),
                "wrong_timing",
            )
            require(
                not bit(old[k]["launched"]) and old[k]["advice"] == "hold.replan",
                "wrong_baseline",
            )
            require(
                all(r[x] == old[k][x] for x in ("last5_min", "last5_max")), "different_support"
            )
            require(r["hint"] == "support.recheck", "wrong_hint")
            in_range = 0.12 <= float(r["last5_min"]) <= float(r["last5_max"]) <= 0.155
            require(
                bit(r["launched"]) == in_range
                and r["advice"] == ("launch.checked" if in_range else "hold.replan"),
                "wrong_release",
            )
        comparison["launched"] = sum(bit(r["launched"]) for r in new.values())
        out[stress] = comparison
    return out


def audit(repo, native):
    archive = Archive(repo)
    return dict(
        snapshot=HAND,
        handover=handover(archive),
        single=single_frame(archive),
        feedback=feedback(archive),
        timing=timing(archive, native),
        reviews=reviews(archive),
        fresh=fresh(archive),
        sources=archive.files,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "repo", type=Path, help="local Astra-hand checkout containing the fixed revision"
    )
    parser.add_argument(
        "--native", type=Path, default=default_adapter().with_name("weftlark-sampling")
    )
    parser.add_argument(
        "--check", type=Path, help="compare all metrics and inputs to an archived report"
    )
    args = parser.parse_args()
    actual = audit(args.repo, args.native)
    if args.check:
        require(
            canonical(parse(args.check.read_bytes())) == canonical(actual), "different_results"
        )
        print(f"Verified {len(actual['sources'])} source tables at {HAND}")
    else:
        print(json.dumps(actual, indent=2, ensure_ascii=False))
