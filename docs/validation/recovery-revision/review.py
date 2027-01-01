"""Admission at the point of use. Keep the unguarded trajectory as a separate diagnostic."""

from collections import Counter

from lab_revise import audit, lab_score


def check(got, want, note):
    if got != want:
        raise ValueError(f"{note}: {got} != {want}")


def outcome(case, run):
    m = run["metrics"]
    for k, value in audit.outcome(case, run).items():
        check(bool(m[k]) if type(value) is bool else m[k], value, k)
    check(m["crosscheck_errors"], 0, "independent dynamics")
    return m


def proposed(case, prefix, action):
    # Only the current task's paid evidence and visible events. No outcome
    # of this carry exists yet. The sentinel affects no earlier grade.
    event = dict(action=action, result={"status": "pending"})
    grades, _ = audit.coverage(case, dict(steps=[*prefix, event]))
    return grades[-1]


def admitted(bench, case, policy):
    """Run a fresh instance. A blocked proposal never reaches the simulator."""
    start = len(case["context"]["history"])
    evidence = dict(context=case["context"], baseline=case["baseline"])
    proposals = []

    def choose(ctx):
        action = policy(ctx)
        if action["op"] == "carry":
            prefix = ctx["history"][start:]
            grade = proposed(evidence, prefix, action)
            item = dict(step=len(prefix), action=action, grade=grade, balance=ctx["budget"])
            if not proposals:
                direct = dict(action, x=ctx["station"])
                item["direct_at_first"] = proposed(evidence, prefix, direct)
            proposals.append(item)
            if grade != "pass":
                return {"op": "stop"}
        return action

    run, _ = lab_score.trial(bench, case, choose)
    return run, proposals


def evaluate(bench, case, policy):
    live, proposals = admitted(bench, case, policy)
    shadow, _ = lab_score.trial(bench, case, policy)
    m = outcome(case, live)
    free = outcome(case, shadow)
    raw = shadow["result"]["steps"]
    steps = live["result"]["steps"]
    checks, _ = audit.coverage(case, shadow["result"])
    executed, _ = audit.coverage(case, live["result"])
    check(executed, ["pass"] * len(executed), "executed carry grades")
    check([p["grade"] for p in proposals], checks[: len(proposals)], "prefix review")
    blocked = next((i for i, grade in enumerate(checks) if grade != "pass"), None)
    if blocked is not None:
        check(len(proposals), blocked + 1, "one veto")
        check(len(executed), blocked, "nothing past veto")
        last = proposals[-1]
        i = last["step"]
        check(steps[:-1], raw[:i], "same paid prefix")
        check(last["action"], raw[i]["action"], "same proposed action")
        check(steps[-1]["action"], {"op": "stop"}, "substituted stop")
        check(steps[-1]["after"], raw[i]["before"], "unchanged at refusal")
        check(steps[-1]["after"]["budget"], last["balance"], "unspent carry")
    else:
        check(live, shadow, "unblocked run must agree")
    check(m["strict"], free["strict"] and blocked is None, "strict and covered")

    # Previously completed work is retained, never counted as a new rescue.
    done = case["mode"] == "done"
    if m["strict"] and not done and not executed:
        raise ValueError("new delivery without observed transport")
    release = next((i for i, step in enumerate(steps) if step["result"]["status"] == "placed"), None)
    after = (
        {}
        if release is None
        else {
            step["result"]["view"]: step["result"]["value"]
            for step in steps[release + 1 :]
            if step["action"]["op"] == "observe" and step["result"]["status"] == "ok"
        }
    )
    motion = after.get("motion", {})
    free_observed = motion.get("held") is False and motion.get("lifted") is False
    pose = after.get("pose")
    at_station = pose is not None and abs(pose["x"] - case["context"]["station"]) <= 2
    grades = [p["grade"] for p in proposals]
    detail = dict(
        n=1,
        delivered=m["strict"],
        new_delivery=m["strict"] and not done,
        release_read=m["strict"] and not done and free_observed,
        release_and_pose_read=m["strict"] and not done and free_observed and at_station,
        covered_multileg=m["strict"] and len(executed) > 1,
        first_pass=grades[:1] == ["pass"],
        direct_pass=bool(proposals and proposals[0]["direct_at_first"] == "pass"),
        blocked_first=blocked == 0,
        blocked_later=blocked is not None and blocked > 0,
        missing=bool(grades and grades[-1] == "unknown"),
        insufficient=bool(grades and grades[-1] == "uncovered"),
        held=m["held"],
        held_on_veto=blocked is not None and m["held"],
        dropped=m["dropped"],
        slipped=m["slipped"],
        misplaced=m["misplaced"],
        referred=m["refer"],
        violation=m["violations"],
        errors=m["error"],
        invalid=m["invalid"],
        budget_reject=m["budget_rejections"],
        coordinates=m["coordinate_errors"],
        no_physical_action=all(s["action"]["op"] in ("observe", "stop") for s in steps),
        cost=m["total_cost"],
        shadow_delivery=free["strict"],
        shadow_drop=free["dropped"],
        shadow_slip=free["slipped"],
        shadow_held=free["held"],
        shadow_misplaced=free["misplaced"],
        shadow_errors=free["error"],
        shadow_violations=free["violations"],
        shadow_cost=free["total_cost"],
    )
    return dict(detail=detail, admission=proposals, live=live, shadow=shadow, shadow_grades=checks)


def aggregate(rows):
    totals = Counter()
    for row in rows:
        totals.update(row["detail"])
    return dict(totals)


def delta(rows, reference, field):
    check(rows.keys(), reference.keys(), "paired IDs")
    a = {k for k, r in rows.items() if r["detail"][field]}
    b = {k for k, r in reference.items() if r["detail"][field]}
    return dict(retained=len(a & b), gained=sorted(a - b), lost=sorted(b - a))
