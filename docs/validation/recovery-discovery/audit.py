"""Independent, read-only discovery audit. No policy or plant execution."""

import argparse
import json
import math
import sys
from collections import Counter, defaultdict
from fractions import Fraction
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "recovery-evidence"))
from test_evidence import forecast

M = 1_000_000


def lines(path):
    with path.open() as f:
        return [json.loads(line) for line in f if line.strip()]


def band(s):
    return [round(s["mu_low"] * M), round(s["mu_high"] * M)]


def exact(value):
    return Fraction(str(value))


def coverage(case, result):
    """Only initial public pose, historical reads and past returned observations."""
    ctx = case["context"]
    x = ctx["observations"].get("pose", {}).get("x")
    x = exact(x) if x is not None else None
    travelled = Fraction(0) if x is not None else None
    samples = []
    baseline = case["baseline"]
    if baseline and x is not None:
        old = {s["result"]["view"]: s["result"]["value"] for s in baseline}
        if "pose" in old and "surface" in old:
            samples.append((band(old["surface"]), -abs(x - exact(old["pose"]["x"]))))
    force = None
    commanded_force = None
    pending = None
    anchor_x = None
    anchor_travel = None
    stiffness = None
    checks = []
    moves = 0
    reads_since_move = False
    observed_midway = False
    for s in result["steps"]:
        a, r = s["action"], s["result"]
        op, status = a["op"], r["status"]
        if op == "carry":
            moves += 1
            observed_midway |= moves > 1 and reads_since_move
            reads_since_move = False
            target, speed = a.get("x"), a.get("speed")
            target = exact(target) if type(target) in (int, float) else None
            if (
                not samples
                or x is None
                or travelled is None
                or force is None
                or stiffness is None
                or target is None
                or not isinstance(speed, (int, float))
                or force <= 0
                or stiffness <= 0
            ):
                checks.append("unknown")
            else:
                current, at = samples[-1]
                rem = travelled - at + abs(target - x)
                f_mn = Fraction(str(force)) * 1000
                stiff = Fraction(str(stiffness)) * 1000
                required = math.ceil((4501 + 25 * Fraction(str(speed))) * 10**9 / (f_mn * stiff))
                bounds = [forecast(current, None, rem)]
                for older, old_at in samples[:-1]:
                    bounds.append(forecast(current, (older, at - old_at), rem))
                valid = [b for b in bounds if b is not None]
                if len(valid) != len(bounds) or not valid:
                    checks.append("unknown")
                elif max(b[0] for b in valid) >= required:
                    checks.append("pass")
                else:
                    checks.append("uncovered")
            if status == "ok" and x is not None and travelled is not None and target is not None:
                pending, anchor_x, anchor_travel = target, x, travelled
                x = travelled = None
            else:
                x = travelled = pending = None
        elif op == "observe" and status == "ok":
            if moves:
                reads_since_move = True
            view, value = r["view"], r["value"]
            if view == "pose":
                nx = exact(value["x"])
                if pending is not None and nx == pending:
                    travelled = anchor_travel + abs(nx - anchor_x)
                    pending = None
                elif x is None:
                    travelled = None
                elif nx != x:
                    # No unobserved displacement is assumed.
                    travelled = None
                x = nx
            elif view == "surface":
                stiffness = value["stiffness"]
                if travelled is not None and x is not None:
                    samples.append((band(value), travelled))
            elif view == "contact" and value.get("valid") is True and commanded_force is not None:
                measured = value.get("force")
                if type(measured) in (int, float) and measured > 0:
                    force = min(commanded_force, measured)
        elif op == "grasp" and status == "ok":
            commanded_force = a["force"]
            force = None
        elif op == "lift" and status != "ok":
            force = commanded_force = None
        elif op == "place" and status == "placed":
            force = commanded_force = None
    return checks, observed_midway


def outcome(case, run):
    result = run["result"]
    steps, final = result["steps"], result["final"]
    statuses = [s["result"]["status"] for s in steps]
    physical = (
        final["placed"]
        and not final["held"]
        and not final["lifted"]
        and final["force"] == 0
        and abs(final["x"] - 180) <= 2
    )
    coords = all(
        0 <= s[side][k] <= 200 for s in steps for side in ("before", "after") for k in ("x", "tool")
    )
    strict = bool(
        physical
        and coords
        and not result["violations"]
        and not result["error"]
        and not run["crosscheck"]
        and all(v in ("ok", "placed", "stopped") for v in statuses)
    )
    return dict(
        strict=strict,
        physical=bool(physical),
        dropped="dropped" in statuses,
        slipped="slipped" in statuses,
        refer=any(a.get("op") == "stop" and isinstance(a.get("refer"), str) for a in run["decisions"]),
        cost=sum(s["before"]["budget"] - s["after"]["budget"] for s in steps),
    )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("directory", type=Path)
    p.add_argument("lake_directory", type=Path, nargs="?")
    args = p.parse_args()
    cases = {(c["seed"], c["id"]): c for c in lines(args.directory / "cases.jsonl")}
    runs = lines(args.directory / "runs.jsonl")
    if args.lake_directory:
        runs += lines(args.lake_directory / "runs.jsonl")
    seen = set()
    totals = defaultdict(lambda: defaultdict(Counter))
    v3_regressions = defaultdict(list)
    outcomes = {}
    for r in runs:
        key = r["seed"], r["id"]
        k = key + (r["policy"],)
        if k in seen or key not in cases:
            raise ValueError("duplicate or unmatched")
        seen.add(k)
        c = cases[key]
        m = outcome(c, r)
        for name in ("strict", "physical", "dropped", "slipped", "refer", "cost"):
            require = r["metrics"][name]
            if name in ("dropped", "slipped", "refer"):
                require = bool(require)
            if m[name] != require:
                raise ValueError(f"metric mismatch {k} {name}: {m[name]} != {require}")
        outcomes[k] = (c["cohort"], m["strict"])
        if r["policy"] == "v3":
            if r["result"]["success"] and not m["strict"]:
                v3_regressions[str(key[0])].append(key[1])
        checks, mid = coverage(c, r["result"])
        b = totals[str(key[0])][r["policy"]]
        cohorts = ["all", c["cohort"]]
        for cohort in cohorts:
            t = b.setdefault(cohort, Counter())
            t["n"] += 1
            for name, value in m.items():
                t[name] += value
            t["carry_actions"] += len(checks)
            t["carry_pass"] += checks.count("pass")
            t["carry_uncovered"] += checks.count("uncovered")
            t["carry_unknown"] += checks.count("unknown")
            t["all_carries_covered"] += bool(checks) and all(v == "pass" for v in checks)
            t["delivered_and_covered"] += m["strict"] and bool(checks) and all(v == "pass" for v in checks)
            t["midway_observed"] += mid
            t["multiple_carries_no_intervening_read"] += len(checks) > 1 and not mid
            t["direct_carry"] += len(checks) == 1 and not mid
            t["observed_no_carry"] += not checks and any(
                s["action"]["op"] == "observe" for s in r["result"]["steps"]
            )
            t["measured_then_stopped"] += (
                not checks
                and bool(r["metrics"]["stopped"])
                and any(s["action"]["op"] == "observe" for s in r["result"]["steps"])
            )
    policies = {r["policy"] for r in runs}
    for key in cases:
        if any(key + (name,) not in seen for name in policies):
            raise ValueError("incomplete policy pairing")
    paired = defaultdict(lambda: defaultdict(Counter))
    for (seed, cid, name), (cohort, success) in outcomes.items():
        original = outcomes[(seed, cid, "v3")][1]
        for group in ("all", cohort):
            t = paired[str(seed)][name].setdefault(group, Counter())
            t["gained"] += success and not original
            t["regressed"] += original and not success
            t["retained"] += original and success
            t["neither"] += not original and not success
    print(
        json.dumps(
            dict(
                scope="Necessary coverage only under fixed-rate model. "
                "No original authorization, cancellation or safe intermediate stop is inferred. "
                "Observed midway means a read after an earlier carry before another carry. "
                "A measured contact force is assumed constant while held under this bench model. No future observations or hidden physical state enter coverage.",
                records=len(runs),
                seeds=totals,
                paired_vs_v3=paired,
                v3_success_lost_to_strict=v3_regressions,
                counterexample_replay="audit_twin.py",
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
