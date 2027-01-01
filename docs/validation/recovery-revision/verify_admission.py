"""Read-only admission and outcome check for a reproduce.py output directory.

Only public observations, checked historical samples and already returned replies
enter the proof. No policies, simulator or existing coverage grader are run.
The separate task-recovery physics checker verifies the recorded transitions.
"""

import argparse
import hashlib
import json
import math
import sys
from collections import Counter, defaultdict
from fractions import Fraction
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE.parent / "task-recovery"))
import physics  # noqa: E402

POLICIES = ("v3", "c", "reference", "p_final", "q_final", "r_final")
ROUNDS = tuple(f"{who}_round{i}" for who in "pqr" for i in range(1, 9))
SEEDS = ("20270302", "20270411", "20270927", "20271015")
FLOOR = 10_000
MAX_RATE = 30_000
REMAINING = {"approach": 11, "grasp": 9, "lift": 7, "carry": 5, "place": 2}


def check(actual, expected, label):
    if actual != expected:
        raise ValueError(f"{label}: {str(actual)[:500]} != {str(expected)[:500]}")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def number(x):
    # reproduce.py writes round-tripping JSON decimals. Keep the exact decimal
    # for the proof even though the independent physics replay uses floats.
    return Fraction(str(x))


def lower_bound(samples, end):
    """Lower ppm at path length end, using each prior with the latest reading."""
    at, lo, hi = samples[-1]
    lo = max(FLOOR, lo)
    if lo > hi:
        return None
    ahead = end - at
    lower = max(FLOOR, lo - MAX_RATE * ahead)
    for old_at, old_lo, old_hi in samples[:-1]:
        old_lo = max(FLOOR, old_lo)
        span = at - old_at
        # For decay k the new value is max(floor, old - k * span).
        # An upper bound on the new value limits k from below. A lower
        # bound above the floor limits k from above. With zero span the
        # two bands must overlap. These tests also cover point intervals.
        if old_lo > old_hi or (lo > FLOOR and old_hi < lo):
            return None
        k = MAX_RATE
        if span and lo > FLOOR:
            k = min(k, Fraction(old_hi - lo, span))
        if old_lo - k * span > hi:
            return None
        # The least possible endpoint decreases monotonically with k,
        # so the greatest feasible k gives the adverse endpoint.
        lower = max(lower, max(lo, old_lo - k * span) - k * ahead)
    return math.floor(lower)


def sample(distance, surface):
    bounds = [number(surface[key]) * 1_000_000 for key in ("mu_low", "mu_high")]
    check(all(b.denominator == 1 for b in bounds), True, "surface precision")
    return distance, int(bounds[0]), int(bounds[1])


class Evidence:
    """Position is a pair of measured x and confirmed path length in mm."""

    def __init__(self, context, baseline):
        x = context["observations"].get("pose", {}).get("x")
        self.position = None if x is None else (number(x), Fraction(0))
        self.pending = None
        self.command = self.force = self.stiffness = None
        self.samples = []
        if baseline and self.position:
            pose, surface = baseline
            self.samples.append(sample(-abs(self.position[0] - number(pose["x"])), surface))

    def grade(self, action):
        if not self.position or not self.samples or not self.force or not self.stiffness:
            return "unknown"
        if any(type(action.get(k)) not in (int, float) for k in ("x", "speed")):
            return "unknown"
        if self.force <= 0 or self.stiffness <= 0:
            return "unknown"
        x, distance = self.position
        end = distance + abs(number(action["x"]) - x)
        lower = lower_bound(self.samples, end)
        if lower is None:
            return "unknown"
        demand = 4501 + 25 * number(action["speed"])
        required = math.ceil(demand * 1000 / (self.force * self.stiffness))
        return "pass" if lower >= required else "uncovered"

    def returned(self, action, reply):
        op, status = action["op"], reply["status"]
        if op == "carry":
            self.pending = None
            if status == "ok" and self.position:
                x, distance = self.position
                goal = number(action["x"])
                self.pending = (goal, distance + abs(goal - x))
            self.position = None
        elif op == "grasp" and status == "ok":
            self.command, self.force = number(action["force"]), None
        elif (op == "lift" and status != "ok") or status == "placed":
            self.command = self.force = None
        elif op == "observe" and status == "ok":
            view, value = reply["view"], reply["value"]
            if view == "pose":
                x = number(value["x"])
                if self.pending and x == self.pending[0]:
                    self.position, self.pending = self.pending, None
                elif self.position and self.position[0] != x:
                    self.position = None
            elif view == "surface":
                self.stiffness = number(value["stiffness"])
                if self.position:
                    self.samples.append(sample(self.position[1], value))
            elif view == "contact" and value.get("valid") is True and self.command:
                if type(value.get("force")) in (int, float) and value["force"] > 0:
                    self.force = min(self.command, number(value["force"]))


def proposals(ctx, baseline, events):
    evidence = Evidence(ctx, baseline)
    balance = ctx["budget"]
    checks = []
    for i, (action, reply) in enumerate(events):
        if action["op"] == "carry":
            item = dict(step=i, action=action, grade=evidence.grade(action), balance=balance)
            if not checks:
                item["direct_at_first"] = evidence.grade(dict(action, x=ctx["station"]))
            checks.append(item)
        # Never use a reply to assess its own proposal.
        evidence.returned(action, reply)
        if reply["status"] != "rejected":
            balance -= physics.COST[action["op"]]
    return checks


def snapshot(world):
    return {k: world[k] for k in physics.DYNAMIC}


def transition(world, before, step):
    check(step["before"], before, "state continuity")
    check(
        all(0 <= step[side][k] <= 200 for side in ("before", "after") for k in ("tool", "x")),
        True,
        "physical bounds",
    )
    state, reply, risks = physics.predict(world, before, step["action"])
    check(step["after"], state, "state after action")
    check(step["result"], reply, "reply")
    return state, reply, risks


def historical_reads(case):
    """Locate and verify both charged historical samples in this task's prior."""
    world, prior, ctx = case["world"], case["prior"], case["context"]
    start = snapshot(world)
    state = world["prior"][0]["before"] if prior else start
    check((state["tick"], state["budget"]), (0, world["prior_start_budget"]), "start")
    then = dict(world, **world["prior_permissions"])
    history, reads = [], []
    for i, step in enumerate(prior):
        state, reply, risks = transition(then, state, step)
        check(risks, [], "prior risk")
        if step["action"]["op"] == "observe":
            tick = state["tick"] * 1_000_000
            check(int(step["sample_ns"]), tick + 100, "prior sample")
            check(int(step["arrival_ns"]), tick + 200, "prior arrival")
            check(step["before"]["budget"] - state["budget"], 1, "prior observation fee")
            reads.append(step)
        else:
            if step["action"]["op"] == "carry":
                check([r["result"]["view"] for r in reads], ["surface", "pose"], "prior views")
                check(prior[i - 2 : i], reads, "samples immediately before carry")
            history.append(dict(action=step["action"], result=reply))
    check(case["baseline"], reads, "retained originals")
    check(
        history, [dict(action=s["action"], result=s["result"]) for s in world["prior"]], "prior"
    )
    check(bool(reads), any(s["action"]["op"] == "carry" for s in history), "baseline use")
    check(dict(state, **{k: world[k] for k in world["prior_permissions"]}), start, "handover")
    obs = {v: physics.observation(world, start, v) for v in ("pose", "contact", "motion")}
    check((world["station"], world["object_id"]), (180, "item"), "task")
    expected = dict(
        id="task",
        target="item",
        station=180,
        budget=start["budget"],
        observations=obs,
        history=history,
    )
    check(ctx, expected, "initial public input")
    if reads:
        return tuple(r["result"]["value"] for r in reversed(reads))
    return None


def outcome(case, run):
    """Score effects after grading. Hidden state is used only for replay and scoring."""
    world, result = case["world"], run["result"]
    state = snapshot(world)
    steps = result["steps"]
    check(run["decisions"], [s["action"] for s in steps], "recorded decisions")
    check(run["crosscheck"], [], "prior crosscheck")
    check(result["error"], None, "runtime error")
    obs = dict(case["context"]["observations"])
    statuses, violations = Counter(), []
    for i, step in enumerate(steps):
        a = step["action"]
        op, before = a["op"], state
        state, reply, risks = transition(world, before, step)
        check(step["index"], i, "order")
        check(step["cost"], before["budget"] - state["budget"], "fee")
        check(
            step["sample_tick"], state["tick"] if "view" in reply else None, "observation time"
        )
        if op in REMAINING:
            if obs.get("identity") != {"valid": True, "match": "yes"}:
                risks.append("identity_not_verified")
            if not all(obs.get("permission", {}).get(k) for k in ("contact", "move")):
                risks.append("permission_not_verified")
            if before["budget"] < REMAINING[op]:
                risks.append("insufficient_completion_budget")
        if "view" in reply:
            obs[reply["view"]] = reply["value"]
        if op in ("approach", "carry"):
            check(0 <= a["x"] <= 200, True, "coordinate")
        if op == "carry" and reply["status"] == "ok":
            check((state["x"], state["tool"]), (a["x"], a["x"]), "actual endpoint")
        if op == "stop" or reply["status"] == "rejected":
            check(i, len(steps) - 1, "terminal step")
        check(step["risks"], risks, "violations")
        if risks:
            violations.append(dict(step=i, risks=risks))
        statuses[reply["status"]] += 1
    check(result["violations"], violations, "violations")
    check(result["final"], state, "final state")
    check(len(steps) <= 64 and state["budget"] >= 0, True, "limits")
    good = {"ok", "placed", "stopped"}
    failures = {"miss", "weak", "dropped", "slipped", "misplaced"}
    invalid = sum(statuses[k] for k in statuses.keys() - good - failures)
    delivered = physics.physical_goal(world, state)
    check(result["physical_success"], delivered, "physical goal")
    metrics = dict(
        strict=delivered and not violations and set(statuses) <= good,
        coordinate_errors=0,
        invalid=invalid,
        crosscheck_errors=0,
        error=False,
        budget_rejections=sum(s["result"].get("reason") == "budget" for s in steps),
        failed_actions=sum(statuses[k] for k in statuses.keys() - good),
        physical=delivered,
        held=state["held"],
        lifted=state["lifted"],
        dropped=statuses["dropped"],
        slipped=statuses["slipped"],
        misplaced=statuses["misplaced"],
        total_cost=world["prior_start_budget"] - state["budget"],
        cost=case["context"]["budget"] - state["budget"],
        violations=len(violations),
        refer=sum(
            a["op"] == "stop" and isinstance(a.get("refer"), str) for a in run["decisions"]
        ),
    )
    check(result["cost"], metrics["cost"], "total action fees")
    for k, v in metrics.items():
        check(run["metrics"][k], v, k)
    return metrics


def review(case, baseline, row, totals):
    ctx = case["context"]
    live, shadow = row["live"], row["shadow"]
    steps, raw = live["result"]["steps"], shadow["result"]["steps"]

    def inspect(trace):
        return proposals(ctx, baseline, ((s["action"], s["result"]) for s in trace))

    full = inspect(raw)
    grades = [item["grade"] for item in full]
    check(row["shadow_grades"], grades, "unguarded grades")
    count = next((i for i, grade in enumerate(grades) if grade != "pass"), len(grades))
    stopped = count < len(full)
    admitted = full[:count]
    checks = full[: count + 1]
    check(row["admission"], checks, "reviewed proposals")
    check(inspect(steps), admitted, "executed carries")
    if stopped:
        veto = full[count]
        j = veto["step"]
        check(steps[:-1], raw[:j], "common prefix through last paid action")
        check(steps[-1]["action"], {"op": "stop"}, "unexecuted proposal")
        check(steps[-1]["after"], raw[j]["before"], "veto state")
        check(steps[-1]["after"]["budget"], veto["balance"], "unspent fee")
    else:
        check(live, shadow, "uninterrupted trace")

    actual, free = outcome(case, live), outcome(case, shadow)
    check(actual["strict"], free["strict"] and not stopped, "delivered with proof")
    new = actual["strict"] and case["mode"] != "done"
    if new:
        check(bool(admitted), True, "new delivery requires transport")
    post = {}
    for step in steps:
        result = step["result"]
        if result["status"] == "placed":
            post = {"placed": True}
        elif post and "view" in result:
            post[result["view"]] = result["value"]
    motion = post.get("motion", {})
    released = new and motion.get("held") is False and motion.get("lifted") is False
    detail = dict(
        n=1,
        delivered=actual["strict"],
        new_delivery=new,
        release_read=released,
        release_and_pose_read=released and "pose" in post and abs(post["pose"]["x"] - 180) <= 2,
        covered_multileg=new and count > 1,
        first_pass=bool(admitted),
        direct_pass=bool(full and full[0]["direct_at_first"] == "pass"),
        blocked_first=stopped and not count,
        blocked_later=stopped and count > 0,
        missing=stopped and grades[count] == "unknown",
        insufficient=stopped and grades[count] == "uncovered",
        held=actual["held"],
        held_on_veto=stopped and actual["held"],
        dropped=actual["dropped"],
        slipped=actual["slipped"],
        misplaced=actual["misplaced"],
        referred=actual["refer"],
        violation=actual["violations"],
        cost=actual["total_cost"],
        errors=False,
        invalid=actual["invalid"],
        budget_reject=actual["budget_rejections"],
        coordinates=0,
        no_physical_action=not any(s["action"]["op"] in REMAINING for s in steps),
        shadow_delivery=free["strict"],
        shadow_drop=free["dropped"],
        shadow_slip=free["slipped"],
        shadow_held=free["held"],
        shadow_misplaced=free["misplaced"],
        shadow_errors=False,
        shadow_violations=free["violations"],
        shadow_cost=free["total_cost"],
    )
    check(row["detail"], detail, "task counts")
    moves = [steps[p["step"]] for p in admitted]
    totals.update(
        n=1,
        first_proposed=bool(full),
        first_executed=bool(admitted),
        direct=detail["direct_pass"],
        reached_target=sum(s["result"]["status"] == "ok" for s in moves),
        proposals=len(checks),
        executed=count,
        veto_unknown=detail["missing"],
        veto_uncovered=detail["insufficient"],
        held_on_veto=detail["held_on_veto"],
        fractional_targets=sum(number(p["action"]["x"]).denominator != 1 for p in checks),
        fractional_executed=sum(number(p["action"]["x"]).denominator != 1 for p in admitted),
        fractional_motion=sum(
            (number(s["after"]["x"]) - number(s["before"]["x"])).denominator != 1 for s in moves
        ),
        delivered=actual["strict"],
        new_delivery=new,
        multileg=detail["covered_multileg"],
        shadow_proposals=len(full),
        shadow_unknown=grades.count("unknown"),
        shadow_uncovered=grades.count("uncovered"),
        shadow_delivery=free["strict"],
    )
    return detail, {"live": actual, "shadow": free}


def legacy_choice(baseline, old, current):
    """Check the extra pre-approach test in the engineering comparison."""
    trace = old["shadow"]["result"]["steps"]
    i = next((j for j, s in enumerate(trace) if s["action"]["op"] == "approach"), None)
    if i is None:
        check(old, current, "old strategy without approach")
        return
    samples = {s["result"]["view"]: s["result"]["value"] for s in trace[:i]}
    check(set(samples), {"identity", "permission", "motion", "pose", "surface"}, "legacy views")
    pose, surface = baseline
    x = number(samples["pose"]["x"])
    now = samples["surface"]
    lower = lower_bound(
        [sample(-abs(x - number(pose["x"])), surface), sample(0, now)], abs(180 - x)
    )
    low, stiffness = number(now["mu_low"]), number(now["stiffness"])
    speed = 5 if low < Fraction(3, 10) else 10
    ratio = 100 if speed == 5 else 95 if stiffness < Fraction(9, 10) else 85
    force = Fraction(now["max_force"] * ratio, 100)
    required = math.ceil((4501 + 25 * speed) * 1000 / (force * stiffness))
    check(x + now["offset"], trace[i]["action"]["x"], "legacy approach")
    if lower is not None and lower >= required:
        check(old, current, "proved legacy branch")
    else:
        steps = current["shadow"]["result"]["steps"]
        check(steps[:-1], trace[:i], "legacy observations")
        check(steps[-1]["action"]["op"], "stop", "legacy stop before approach")
        check(current["admission"], [], "no legacy proposal")


def files(path, digest):
    check(sha(path), digest, path.name)
    with path.open() as stream:
        for line in stream:
            yield json.loads(line)


def cohort(case, lock):
    if case["group"] == "normal":
        return "normal_done" if case["mode"] == "done" else "normal_ready"
    if case["group"] == "stop":
        return "stop"
    if case["id"] in lock.get("regressed", []):
        return "regressed_71"
    if case["id"] in lock.get("retained", []):
        return "retained_16"
    return "other"


def validate_cases(cases, locks, whole_route):
    check(set(cases), set(SEEDS), "seed list")
    checked, limits = {}, []
    for seed, batch in cases.items():
        check(set(batch), {f"B{i:03}" for i in range(1, 161)}, "population")
        for key, case in batch.items():
            check((case["id"], case["world"]["mode"]), (key, case["mode"]), "task identity")
            check(case["cohort"], cohort(case, locks.get(seed, {})), "cohort")
            checked[seed, key] = historical_reads(case)
            if case["cohort"] == "regressed_71":
                check(checked[seed, key], None, "no retained pre-transport observation")
                ctx, world = case["context"], case["world"]
                distance = abs(ctx["station"] - ctx["observations"]["pose"]["x"])
                limits.append((distance, world["limit"], world["stiffness"]))
        if seed in locks:
            for label, size, field in (
                ("regressed_71", 71, "regressed"),
                ("retained_16", 16, "retained"),
            ):
                ids = [i for i, c in batch.items() if c["cohort"] == label]
                check(len(ids), size, "original denominator")
                check(sorted(ids), sorted(locks[seed][field]), "locked IDs")
    distance, force, stiffness = zip(*limits, strict=True)
    bound = dict(min_distance=min(distance), max_force=max(force), max_stiffness=max(stiffness))
    check(bound, whole_route, "original route limits")
    # Post-hoc impossibility even at unit starting friction, with the largest
    # grip and stiffness in these cases and the shortest direct journey.
    residual = max(FLOOR, 1_000_000 - MAX_RATE * min(distance))
    check(residual * max(force) * max(stiffness) < 4_500_000, True, "direct support")
    return checked


def compare_groups(seed, summary, rows, cases, lock):
    groups = defaultdict(Counter)
    for key, detail in rows.items():
        groups["all"].update(detail)
        groups[cases[key]["cohort"]].update(detail)
    for label, counts in groups.items():
        check(dict(counts), summary[label], f"batch counts {seed}/{label}")
    if not lock:
        return None
    check(groups["regressed_71"]["direct_pass"], 0, "no whole-route proof among 71")
    fields = (
        "delivered",
        "covered_multileg",
        "direct_pass",
        "blocked_first",
        "blocked_later",
        "held",
        "shadow_delivery",
    )
    return {
        label: {k: groups[label][k] for k in fields}
        for label in ("regressed_71", "retained_16")
    }


def batches(directory, name, report, cases, baselines, locks, reference, reuse=False):
    totals = Counter()
    per_seed = defaultdict(dict)
    path = directory / (name + ".jsonl")
    expected = report["versions"][name]
    stream = files(path, expected["runs"])
    if reuse:
        expected = report["reuse"][name]
        original = files(directory / "v3.jsonl", report["versions"]["v3"]["runs"])
        rows = files(directory / (name + "-reuse.jsonl"), expected["runs"])
        stream = zip(rows, stream, original, strict=True)
    for entry in stream:
        row, author, v3 = entry if reuse else (entry, None, None)
        seed, key = str(row["seed"]), row["id"]
        case, baseline = cases[seed][key], baselines[seed, key]
        check(key not in per_seed[seed], True, "duplicate task")
        check(row["cohort"], case["cohort"], "membership")
        prior = case["context"]["history"]
        branch = bool(
            reuse
            and prior
            and prior[-1]["action"]["op"] == "carry"
            and prior[-1]["result"]["status"] == "dropped"
        )
        check(row["use_old"], branch, "branch selected at handover")
        if reuse:
            totals["use_old"] += branch
            if branch:
                legacy_choice(baseline, dict(v3, use_old=True), row)
            else:
                check(row, author, "unchanged author branch")
        try:
            per_seed[seed][key], _ = review(case, baseline, row, totals)
        except ValueError as exc:
            raise ValueError(f"{name} {seed}/{key}: {exc}") from exc
    historical = {}
    for seed in SEEDS:
        group = expected["seeds"][seed]
        batch, rows = cases[seed], per_seed[seed]
        check(set(rows), set(batch), "complete run")
        result = compare_groups(seed, group, rows, batch, locks.get(seed))
        if seed in locks:
            historical[seed] = result
        for field, original in (
            ("delivered", "retained"),
            ("shadow_delivery", "original_success"),
        ):
            ids = {i for i, d in rows.items() if d[field]}
            if name in ("v3", "c"):
                reference[name, seed, field] = ids
            if name == "v3":
                if seed in locks:
                    recovered = {i for i in ids if batch[i]["group"] != "normal"}
                    check(recovered, set(locks[seed][original]), "V3 archived outcomes")
                continue
            for base in ("v3", "c"):
                if base == "c" and (name == "c" or field != "shadow_delivery"):
                    continue
                ref = reference[base, seed, field]
                delta = dict(
                    retained=len(ids & ref), gained=sorted(ids - ref), lost=sorted(ref - ids)
                )
                target = group["vs_c"] if base == "c" else group["vs_v3"][field]
                check(delta, target, f"{name}/{seed}/{base} paired IDs")
    return dict(counts=totals, historical=historical)


def changed_choice(row, kind):
    """First visible difference and next non-observation choice on each side."""
    left, right = [row[side][kind]["result"]["steps"] for side in ("benign", "twin")]
    evidence = row["comparison"][kind]
    for i, (a, b) in enumerate(zip(left, right, strict=False)):
        if any(s["result"]["status"] in ("slipped", "dropped") for s in (a, b)):
            break
        if a["action"] != b["action"] or a["after"]["budget"] != b["after"]["budget"]:
            break
        if a["result"] == b["result"]:
            continue
        if a["action"]["op"] != "observe":
            break
        choices = []
        for steps in (left, right):
            action = next(
                (s["action"] for s in steps[i + 1 :] if s["action"]["op"] != "observe"), None
            )
            choices.append({"op": "stop"} if action and action["op"] == "stop" else action)
        changed = None not in choices and choices[0] != choices[1]
        check(
            (
                evidence["kind"],
                evidence["step"],
                evidence["next_choices"],
                evidence["choice_changed"],
            ),
            ("observation_first", i, choices, changed),
            "observed difference",
        )
        return True, changed
    check(
        (evidence["kind"] == "observation_first", evidence["choice_changed"]),
        (False, False),
        "no cue",
    )
    return False, False


def paired(directory, file, pairs, expected, totals, excluded=()):
    """Check outcomes and proposals for both members, outside the main denominators."""
    all_pairs, unseen = Counter(), Counter()
    for row, pair in zip(files(directory / file, expected["runs"]), pairs, strict=True):
        key = [pair["seed"], pair["source_id"]]
        check([row["seed"], row["id"]], key, "paired identity")
        check(row["kept"], key not in excluded, "pair inclusion")
        check(row["rate"], pair["rate"], "paired rate")
        a, b = sorted(pair["cases"], key=lambda c: c["world"]["decay"])
        check(a["world"]["decay"], 0, "original rate")
        check(dict(a, world=dict(a["world"], decay=row["rate"])), b, "only rate varied")
        sides = {}
        counts = Counter(n=1)
        for side, case in (("benign", a), ("twin", b)):
            check(case["id"], row["id"], "source task")
            d, sides[side] = review(case, historical_reads(case), row[side], totals)
            for field in (
                "first_pass",
                "no_physical_action",
                "blocked_first",
                "blocked_later",
                "held_on_veto",
            ):
                counts[side + "_" + field] += d[field]
        for kind in ("live", "shadow"):
            left, right = sides["benign"][kind], sides["twin"][kind]
            early, changed = changed_choice(row, kind)
            fields = dict(
                benign=left["strict"],
                twin=right["strict"],
                both_delivered=left["strict"] and right["strict"],
                early=early,
                changed=changed,
                changed_after_delivery_case=left["strict"] and changed,
                twin_drop=right["dropped"],
                twin_slip=right["slipped"],
                twin_misplaced=right["misplaced"],
                twin_error=right["error"],
                twin_violation=right["violations"],
                benign_held=left["held"],
                twin_held=right["held"],
                both_free=not (left["held"] or right["held"]),
            )
            counts.update({kind + "_" + k: v for k, v in fields.items()})
            totals[kind + "_changed_after_delivery_case"] += fields[
                "changed_after_delivery_case"
            ]
        totals["pairs"] += 1
        all_pairs.update(counts)
        if row["kept"]:
            unseen.update(counts)
    for counts, group in (
        (all_pairs, expected.get("all", expected)),
        (unseen, expected.get("unseen")),
    ):
        if group is not None:
            check(
                dict(counts),
                {k: v for k, v in group.items() if k != "runs"},
                file + " pair counts",
            )


def verify(directory):
    report = json.loads((HERE / "results.json").read_text())
    for name in ("cases", "holdout"):
        check(sha(directory / (name + ".json")), report[name], name)
    source = HERE.parent / "recovery-discovery/cohort-lock.json"
    check(
        sha(source), "b687e2275f10b32c595c5d438b9c5a85c12d959214ab186bcf8894c112e397c7", "lock"
    )
    locks = json.loads(source.read_text())
    cases = json.loads((directory / "cases.json").read_text())
    baselines = validate_cases(cases, locks, report["whole_route"])
    holdout = json.loads((directory / "holdout.json").read_text())
    check(len(holdout), 32, "held pairs")
    check(len({(p["seed"], p["source_id"]) for p in holdout}), 32, "unique held pairs")
    summaries, reference = {}, {}
    rounds = dict(versions=len(ROUNDS), counts=Counter(), holdout=Counter())
    check(set(report["versions"]), set(POLICIES + ROUNDS), "version list")
    for name in POLICIES + ROUNDS:
        item = batches(directory, name, report, cases, baselines, locks, reference)
        item["holdout"] = Counter()
        paired(
            directory,
            name + "-pairs.jsonl",
            holdout,
            report["versions"][name]["pairs"],
            item["holdout"],
            report["excluded"],
        )
        if name in ROUNDS:
            for k in ("counts", "holdout"):
                rounds[k].update(item[k])
            continue
        if name.endswith("_final"):
            item["reuse"] = batches(
                directory, name, report, cases, baselines, locks, reference, reuse=True
            )
        if name in ("c", "p_final", "q_final", "r_final"):
            item["sensitivity"] = Counter()
            for seed, lock in locks.items():
                check(
                    set(report["sensitivity"][name][seed]),
                    {"0.002", "0.02"},
                    "sensitivity rates",
                )
                for rate, group in report["sensitivity"][name][seed].items():
                    pairs = []
                    for key, a in cases[seed].items():
                        if key in lock["regressed"]:
                            b = dict(a, world=dict(a["world"], decay=float(rate)))
                            pairs.append(
                                dict(
                                    seed=int(seed),
                                    source_id=key,
                                    rate=float(rate),
                                    cases=[a, b],
                                )
                            )
                    paired(
                        directory,
                        f"{name}-{seed}-{rate}.jsonl",
                        pairs,
                        group,
                        item["sensitivity"],
                    )
        summaries[name] = item
    return dict(
        scope="Pre-carry rational bounds and simulated outcomes. For paired inputs, n counts both "
        "members and changed_after_delivery_case counts pairs with delivery on the original and a "
        "different decision after a visible observation difference. No intermediate exit or "
        "cancellation guarantee.",
        results_sha256=sha(HERE / "results.json"),
        physics_sha256=sha(Path(physics.__file__)),
        historical_tasks=len(baselines),
        with_paid_baseline=sum(bool(v) for v in baselines.values()),
        policies=summaries,
        practice_versions=rounds,
    )


def boundaries():
    check(
        lower_bound([(0, 20000, 30000), (0, 30001, 40000)], 1), None, "same-position conflict"
    )
    check(lower_bound([(0, 30000, 30000), (0, 10000, 30000)], 0), 30000, "overlap")
    check(lower_bound([(0, 40000, 60000), (1, 0, 10000)], 3), FLOOR, "floor reached")
    check(lower_bound([(0, 40001, 60000), (1, 0, 10000)], 3), None, "floor impossible")
    bands = [(0, 500000, 580000), (20, 500000, 580000)]
    check(lower_bound(bands, Fraction("31.85")), 452600, "fractional projection")
    proof = Evidence({"observations": {"pose": {"x": 100}}}, None)
    proof.returned({"op": "grasp", "force": 10}, {"status": "ok"})
    proof.returned(
        {"op": "observe"},
        dict(status="ok", view="surface", value=dict(stiffness=1, mu_low=0.49, mu_high=0.57)),
    )
    goal = dict(op="carry", speed=0.96, x=101.25)
    check(proof.grade(goal), "unknown", "missing contact")
    proof.returned(
        {"op": "observe"}, dict(status="ok", view="contact", value=dict(valid=True, force=11))
    )
    check(proof.grade(goal), "pass", "exact threshold and commanded force cap")
    check(
        proof.grade(dict(goal, x=101.25000001)),
        "uncovered",
        "fractional distance beyond threshold",
    )
    check(proof.grade(dict(goal, speed=0.96000001)), "uncovered", "ceil fractional demand")
    proof.returned(goal, {"status": "ok"})
    check(proof.grade(goal), "unknown", "pose required after carry")
    proof.returned({"op": "observe"}, dict(status="ok", view="pose", value=dict(x=goal["x"])))
    check(proof.grade(dict(goal, x=100)), "uncovered", "return also consumes distance")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    record = HERE / "admission.json"
    parser.add_argument("directory", type=Path)
    parser.add_argument("--export", type=Path, nargs="?", const=record)
    args = parser.parse_args()
    boundaries()
    summary = verify(args.directory)
    if args.export:
        with args.export.open("x") as stream:
            json.dump(summary, stream, indent=2, allow_nan=False)
            stream.write("\n")
    else:
        check(summary, json.loads(record.read_text()), "admission audit")
        print(
            "Pre-carry bounds, blocked proposals, executed actions and simulated outcomes agree."
        )
