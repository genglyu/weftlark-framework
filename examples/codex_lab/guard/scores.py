"""Count episodes, decision paths and paired changes with separate denominators."""

from collections import Counter
from statistics import median

from examples.authoring import judge, plan
from weftlark.lock import require

from . import audit, decisions, design, motion, sandbox


def result(case, row, rule):
    decision = row["exits"][rule]
    t = decision["tick"]
    full = row["reference"]
    trajectory = row["recoveries"][str(t)] if t < 20 else full
    failure = audit.actual_fail(full["truth"], case.goal)
    prefix = motion.outcome(judge.grade(full["truth"][:t], case.goal))
    assisted = motion.outcome(trajectory["grade"])
    require(
        assisted != "success" or failure is None or t < failure,
        "erased_violation",
    )
    return t, failure, prefix, assisted


def present(rows, rule):
    total = Counter()
    times = Counter()
    lead = []
    for case, row in rows:
        t, bad, prefix, assisted = result(case, row, rule)
        ask = t < 20
        early = ask and bad is not None and t < bad
        total["base_success"] += bad is None
        total["asks"] += ask
        total["mandated"] += row["exits"][rule]["reason"] in ("unsettled", "travel", "no_state")
        total["early"] += early
        total["late"] += ask and bad is not None and t >= bad
        total["miss"] += not ask and bad is not None
        total["false_stop"] += ask and bad is None
        total["unassisted_" + prefix] += 1
        total["assisted_" + assisted] += 1
        total["gained"] += bad is not None and assisted == "success"
        total["lost"] += bad is None and assisted != "success"
        if early:
            lead.append((bad - t) * 50)
        if ask:
            times[str(t * 50)] += 1
        train = row["exits"][rule]["practice"]
        total[
            "both"
            if train and ask
            else "stop_only"
            if ask
            else "practice_only"
            if train
            else "neither"
        ] += 1
    n = len(rows)
    require(
        n == total["base_success"] + total["early"] + total["late"] + total["miss"]
        and total["asks"] == total["early"] + total["late"] + total["false_stop"]
        and total["base_success"] + total["gained"] - total["lost"] == total["assisted_success"]
        and total["base_success"] - total["false_stop"] == total["unassisted_success"]
        and all(
            sum(total[name + mark] for mark in ("success", "failure", "unknown")) == n
            for name in ("assisted_", "unassisted_")
        )
        and total["gained"] <= total["early"]
        and total["lost"] <= total["false_stop"],
        "unaccounted_first",
    )
    values = {
        k: total[k]
        for k in (
            "base_success",
            "asks",
            "mandated",
            "early",
            "late",
            "miss",
            "false_stop",
            "unassisted_success",
            "unassisted_failure",
            "unassisted_unknown",
            "assisted_success",
            "assisted_failure",
            "assisted_unknown",
            "gained",
            "lost",
            "both",
            "stop_only",
            "practice_only",
            "neither",
        )
    }
    return dict(
        n=n, **values, median_warning_ms=median(lead) if lead else None, asks_ms=dict(times)
    )


def next_tasks(rows, records, rule, *, equal=False, returned=False):
    counts = Counter()
    for case, row in rows:
        key = (case.sdk, case.group, 0) if returned else case.block
        source = records[key]
        if rule in ("always", "never"):
            train = rule == "always"
        else:
            train = row["exits"][rule]["equal" if equal else "practice"]
        old, new = source["old"], source["new"]
        require(
            len(old) == len(design.LATER)
            and (not new or len(new) == len(old))
            and all(r["result"] != "unknown" for r in old),
            "unresolved_reference",
        )
        needed = not all(map(plan.acceptable, old))
        counts["needed"] += needed
        counts["triggered"] += train
        counts["missed_blocks"] += needed and not train
        counts["unneeded"] += train and not needed
        counts["cost"] += source["cost"] * train
        chosen = new if train else old
        for j, before in enumerate(old):
            a = plan.acceptable(before)
            counts["base_success"] += a
            if not chosen:
                counts["abstained"] += 1
                ok = False
            else:
                x = chosen[j]
                ok = plan.acceptable(x)
                counts[x["result"]] += 1
                counts["asks"] += bool(x["asks"])
                counts["silent"] += x["result"] == "failure" and not x["asks"]
            counts["gained"] += not a and ok
            counts["lost"] += a and not ok
    tasks = len(rows) * len(design.LATER)
    require(
        counts["base_success"] + counts["gained"] - counts["lost"] == counts["success"]
        and counts["needed"]
        == counts["triggered"] - counts["unneeded"] + counts["missed_blocks"]
        and sum(counts[k] for k in ("success", "failure", "unknown", "abstained")) == tasks,
        "unaccounted_future",
    )
    keys = (
        "needed",
        "triggered",
        "missed_blocks",
        "unneeded",
        "cost",
        "base_success",
        "success",
        "failure",
        "unknown",
        "abstained",
        "asks",
        "silent",
        "gained",
        "lost",
    )
    return dict(n=len(rows), tasks=tasks, **{k: counts[k] for k in keys})


def compare(rows, records):
    current = {name: present(rows, name) for name in decisions.RULES}
    future = {
        name: next_tasks(rows, records, name) for name in ("never", "always", *decisions.RULES)
    }
    for name in decisions.RULES:
        current[name]["with_later"] = (
            current[name]["assisted_success"] + future[name]["success"]
        )
    same = {name: next_tasks(rows, records, name, equal=True) for name in sandbox.CONTENDERS}
    return dict(current=current, later=future, equal_prefix=same)


def compact(rows, records):
    result = {}
    for name in ("separate", *sandbox.CONTENDERS):
        start = present(rows, name)
        later = next_tasks(rows, records, name)
        result[name] = {
            k: start[k]
            for k in ("n", "base_success", "early", "false_stop", "assisted_success")
        } | {k: later[k] for k in ("triggered", "missed_blocks", "unneeded", "success")}
    return result


def split(rows, records):
    """What happened when the present and future disagreed? No label enters the policy."""
    labels = Counter()
    results = {s: Counter() for s in ("separate", *sandbox.CONTENDERS)}
    for case, row in rows:
        future_bad = not all(map(plan.acceptable, records[case.block]["old"]))
        now_bad = audit.actual_fail(row["reference"]["truth"], case.goal) is not None
        labels[
            ("fail" if now_bad else "pass") + ("_later_gap" if future_bad else "_later_ok")
        ] += 1
        for name, tally in results.items():
            t, bad, _, final = result(case, row, name)
            review = row["exits"][name]["practice"]
            if not now_bad and future_bad:
                tally["practice_only"] += t == 20 and review
                tally["missed_practice"] += not review
                tally["stopped_as_well"] += t < 20 and review
            if now_bad and not future_bad:
                tally["early_no_practice"] += t < bad and not review
                tally["rescued_no_practice"] += final == "success" and not review
                tally["unneeded_practice"] += review
    return dict(ground_truth=labels, decisions=results)


def report(rows, records):
    grouped = {
        family: [(case, r) for case, r in rows if case.family == family]
        for family in ("load", "pulse", "unseen", "jitter", "drift")
    }
    primary = grouped["load"]
    changed = [(c, r) for c, r in primary if c.shift]
    impossible = sum(
        all(map(plan.acceptable, records[(c.sdk, c.group, 0)]["old"]))
        != all(map(plan.acceptable, records[c.block]["old"]))
        for c, _ in changed
    )
    counterfactual = {
        name: next_tasks(changed, records, name, returned=True) for name in decisions.RULES
    }
    return dict(
        groups={k: compare(subset, records) for k, subset in grouped.items()},
        disagreements={k: split(subset, records) for k, subset in grouped.items()},
        by_goal=[
            compact([(c, r) for c, r in primary if c.goal == g], records) for g in design.FIRST
        ],
        by_fixture={
            s: compact([(c, r) for c, r in primary if c.sdk == s], records) for s in design.SDKS
        },
        by_pulse={
            str(k * 50): compact(
                [(c, r) for c, r in rows if c.force and c.force[0] == k], records
            )
            for k, _, _ in design.PULSES
        },
        returned=dict(same_prefix=len(changed), changed_label=impossible, later=counterfactual),
    )
