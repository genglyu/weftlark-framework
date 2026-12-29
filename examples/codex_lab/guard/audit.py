"""Independent chronology, servo recurrence, decisions and qualification checks."""

from collections import Counter

from examples.authoring import bench, judge, policy
from weftlark.lock import canonical, require

from . import backup, design, first, motion, sandbox


def scheduled(case, table):
    # Exact integer nearest-even rounding, independent of the floating player.
    def rounded(x):
        lo, r = divmod(x, 10000)
        return 10 * (lo + int(r > 5000 or (r == 5000 and lo % 2 == 1)))

    return [
        [rounded(g * v) for g, v in zip(case.goal, row, strict=True)]
        for row in policy.validate(table)
    ]


def hard_stop(t, point, goal):
    if point is None:
        return "no_state"
    if max(abs(x) for x in point) > 32000:
        return "travel"
    if t > 16 and any(abs(p - g) > 300 for p, g in zip(point, goal, strict=True)):
        return "unsettled"
    return None


def actual_fail(samples, goal):
    # The number of completed intervals at the first irreversible violation.
    for i, (pos, vel) in enumerate(samples, 1):
        if any(abs(v) > 32000 for v in pos):
            return i
        if i in (17, 18, 19, 20):
            if any(abs(v) > 4000 for v in vel):
                return i
            if any(abs(p - target) > 300 for p, target in zip(pos, goal, strict=True)):
                return i
    return None


def physics(case, record, switch=None, delay=design.HANDOVER):
    """Recompute the model from the referee's mass, force and issued commands."""
    readings, commands, samples = (record[k] for k in ("q", "writes", "truth"))
    n = len(commands)
    require(
        len(readings) == n + int(n < 20)
        and n <= 20
        and len(samples) == n
        and (n == 20 or switch is not None),
        "incorrect_length",
    )
    require(record["grade"] == judge.grade(samples, case.goal), "incorrect_grade")
    fail = actual_fail(samples, case.goal)
    require(fail == motion.violation(samples, case.goal), "different_first_violation")
    outcome = "failure" if fail else "success" if n == 20 else "unknown"
    require(motion.outcome(record["grade"]) == outcome, "incorrect_outcome")
    biases = motion.offsets(case)
    masses = [g * case.load / 1e6 for g in bench.MASSES_G[case.sdk]]
    x, v = [0.0, 0.0], [0.0, 0.0]
    prev = [0, 0]
    for i, q in enumerate(readings):
        require(
            len(q) == 2
            and all(
                type(p) is int and p % 10 == 0 and abs(p - b - r) < 5.000001
                for p, b, r in zip(q, biases[i], x, strict=True)
            ),
            "different_sensor",
        )
        stop = hard_stop(i, q, case.goal) if switch is not None else None
        if i == n:
            require(stop and stop == record["reason"], "unexplained_exit")
            break
        u = commands[i]
        require(
            not stop
            and all(
                type(z) is int and abs(z) <= 18000 and abs(z - a) <= 18000 and z % 10 == 0
                for z, a in zip(u, prev, strict=True)
            ),
            "unauthorized_write",
        )
        if switch is not None and i >= switch:
            predicted = (
                prev
                if i < switch + delay or not i
                else backup.command(case.goal, readings[: i + 1], commands[:i])
            )
            require(u == predicted, "different_backup")
        prev = u
        for j, (m, k, d) in enumerate(zip(masses, (17, 23), (0.22, 0.29), strict=True)):
            force = 0
            if case.force and case.force[:2] == (i, j):
                force = case.force[2] * 1000  # mN to kg µm/s²
            for _ in range(25):
                v[j] = (m * v[j] + 0.002 * (k * (u[j] - x[j]) + force)) / (m + 0.002 * d)
                x[j] += 0.002 * v[j]
        for actual, saved in zip((x, v), samples[i], strict=True):
            require(
                all(abs(r - p) <= 1e-6 for r, p in zip(actual, saved, strict=True)),
                "wrong_physics",
            )
    require(n < 20 or record["reason"] is None, "excess_request")
    return outcome


def rule_results(goal, q, answers):
    """A second implementation, without watch.expected or the decision driver."""
    require(answers.keys() == set(sandbox.CONTENDERS), "missing_monitor")
    manual = {}
    limit = 20
    for i, p in enumerate(q):
        hard = hard_stop(i, p, goal)
        if i >= 17:
            for j in (0, 1):
                error, delta = p[j] - goal[j], p[j] - q[i - 1][j]
                if abs(error) >= 300:
                    manual.setdefault("position_margin", i)
                if abs(delta) >= 200:
                    manual.setdefault("motion_margin", i)
                if i == 19 and abs(error + delta) > 285:
                    manual.setdefault("last_projection", i)
        if hard:
            limit = i
            break
    count = min(limit + 1, 20)
    require(
        len(q) >= count
        and all(
            len(stream) == count
            and all(len(f) == 2 and type(f[0]) is bool and type(f[1]) is bool for f in stream)
            for stream in answers.values()
        ),
        "answers_past_exit_or_missing",
    )
    original = (limit, hard)
    motion_stop = min(
        (
            original,
            (manual.get("position_margin", 20), "position_margin"),
            (manual.get("motion_margin", 20), "motion_margin"),
        ),
        key=lambda p: p[0],
    )
    projected = min(
        (motion_stop, (manual.get("last_projection", 20), "last_projection")),
        key=lambda p: p[0],
    )
    results = {}
    for name, (tick, reason) in (
        ("original", original),
        ("separate", original),
        ("motion", motion_stop),
        ("projection", projected),
    ):
        reopen = projected[0] < 20 if name == "separate" else tick < 20
        results[name] = dict(tick=tick, reason=reason, practice=reopen, equal=reopen)
    for name, stream in answers.items():
        i = next((k for k, flags in enumerate(stream) if flags[0]), limit)
        results[name] = dict(
            tick=i,
            reason="monitor" if i < limit else hard,
            practice=stream[min(i, 19)][1],
            equal=stream[-1][1],
        )
    return results


def first_trials(root, workers):
    all_rows = []
    tables = design.memories()
    for sdk in design.SDKS:
        for case, row in first.read(root, sdk):
            ref = row["reference"]
            physics(case, ref)
            schedule = scheduled(case, tables[sdk][case.group])
            require(schedule == ref["writes"], "different_schedule")
            chosen = rule_results(case.goal, ref["q"], row["answers"])
            require(canonical(chosen) == canonical(row["exits"]), "different_decision")
            # Include fresh isolated executions in reverse prefix order. The
            # result cannot depend on having seen the previous request.
            for slot, proc in workers.items():
                replies = row["answers"][slot]
                for t in reversed(range(len(replies))):
                    packet = sandbox.packet(case.goal, schedule, ref["q"][: t + 1])
                    require(sandbox.call(proc, packet)[:2] == replies[t], "different_reply")
            arms = row["recoveries"]
            require(
                {str(e["tick"]) for e in chosen.values() if e["tick"] < 20} == arms.keys(),
                "unpaired_handover",
            )
            for key, run in arms.items():
                t = int(key)
                require(
                    run["q"][: t + 1] == ref["q"][: t + 1]
                    and run["writes"][:t] == schedule[:t]
                    and run["truth"][:t] == ref["truth"][:t],
                    "prefix_changed",
                )
                physics(case, run, t)
            all_rows.append((case, row))
    require(
        Counter(c.family for c, _ in all_rows)
        == Counter(load=660, pulse=360, unseen=120, jitter=60, drift=60),
        "other_conditions",
    )
    by_case = {c: r for c, r in all_rows}
    for case, row in all_rows:
        if case.family == "unseen":
            before = design.Case(case.sdk, case.group, 0, case.goal)
            a = by_case[before]
            require(
                a["reference"]["q"] == row["reference"]["q"]
                and a["answers"] == row["answers"]
                and a["exits"] == row["exits"],
                "future_leak",
            )
    return all_rows
