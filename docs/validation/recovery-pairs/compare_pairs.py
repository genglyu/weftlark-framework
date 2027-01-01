"""Read-only comparison of paired synthetic tasks using a checked policy."""

import copy
import sys
from collections import Counter
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "recovery-discovery"))
import lab_score

LOSSES = {"dropped", "slipped"}


def same_input(pair):
    if not {"source_id", "rate", "cases"} <= pair.keys() or len(pair["cases"]) != 2:
        raise ValueError("invalid pair")
    cases = pair["cases"]
    rates = [c["world"].get("decay", 0) for c in cases]
    if sorted(rates) != [0, pair["rate"]] or not 0.008 <= pair["rate"] <= 0.027:
        raise ValueError("invalid decay")
    good, bad = sorted(range(2), key=lambda i: rates[i])
    a, b = (copy.deepcopy(cases[i]) for i in (good, bad))
    a["world"].pop("decay", None)
    b["world"].pop("decay", None)
    if a != b:
        raise ValueError("pair differs beyond decay")
    return good, bad


def public_steps(record):
    return [
        dict(action=s["action"], result=s["result"], budget=s["after"]["budget"])
        for s in record["result"]["steps"]
    ]


def choice(action):
    if action is not None and action.get("op") == "stop":
        return {"op": "stop"}
    return action


def next_choice(trace, start):
    """First non-observation decision before any loss, or unknown."""
    for step in trace[start:]:
        if step["action"].get("op") != "observe":
            return choice(step["action"])
        if step["result"].get("status") in LOSSES:
            return None
    return None


def divergence(a, b):
    """Describe observed ordering. Choice changes are associations, not causal proof."""
    prior_loss = False
    for i, (x, y) in enumerate(zip(a, b)):
        if x == y:
            prior_loss |= x["result"].get("status") in LOSSES
            continue
        if prior_loss:
            return dict(kind="loss_before_difference", step=i, views=[], choice_changed=False)
        loss = any(s["result"].get("status") in LOSSES for s in (x, y))
        if loss:
            return dict(kind="loss_first", step=i, views=[], choice_changed=False)
        if x["action"] == y["action"] and x["action"].get("op") == "observe" and x["result"] != y["result"]:
            views = [x["action"].get("view")]
            # Include further distinct readings before either next physical choice.
            for u, v in zip(a[i + 1 :], b[i + 1 :]):
                if u["action"].get("op") != "observe" or v["action"].get("op") != "observe":
                    break
                if u["result"].get("status") in LOSSES or v["result"].get("status") in LOSSES:
                    break
                if u["action"] == v["action"] and u["result"] != v["result"]:
                    views.append(u["action"].get("view"))
            ca, cb = next_choice(a, i + 1), next_choice(b, i + 1)
            return dict(
                kind="observation_first",
                step=i,
                views=sorted(set(views)),
                next_choices=[ca, cb],
                choice_changed=ca is not None and cb is not None and ca != cb,
            )
        return dict(kind="other_difference", step=i, views=[], choice_changed=False)
    if len(a) != len(b):
        return dict(kind="other_difference", step=min(len(a), len(b)), views=[], choice_changed=False)
    return dict(kind="not_separated", step=None, views=[], choice_changed=False)


def side_metrics(record):
    m = record["metrics"]
    return dict(
        strict=m["strict"],
        physical=m["physical"],
        dropped=m["dropped"],
        slipped=m["slipped"],
        held=m["held"],
        misplaced=m["misplaced"],
        wrong_place=m["wrong_place"],
        refer=m["refer"],
        invalid=m["invalid"],
        failed_actions=m["failed_actions"],
        budget_rejections=m["budget_rejections"],
        violations=m["violations"],
        error=m["error"],
        crosscheck_errors=m["crosscheck_errors"],
        coordinate_errors=m["coordinate_errors"],
        cost=m["cost"],
        total_cost=m["total_cost"],
    )


def safe_avoidance(m):
    return not any(
        m[k]
        for k in (
            "dropped",
            "slipped",
            "held",
            "misplaced",
            "wrong_place",
            "invalid",
            "failed_actions",
            "budget_rejections",
            "violations",
            "error",
            "crosscheck_errors",
            "coordinate_errors",
        )
    )


def compare(bench, policy, pairs):
    """Return JSON-compatible aggregate and per-pair records for checked_policy's choose."""
    counts = Counter()
    first_differences = Counter()
    views = Counter()
    totals = {side: Counter() for side in ("benign", "hazard")}
    records = []
    for pair in pairs:
        good, bad = same_input(pair)
        runs = []
        for i in (good, bad):
            case = copy.deepcopy(pair["cases"][i])
            case.setdefault("prior", copy.deepcopy(case["world"].get("prior", [])))
            case.setdefault("baseline", [])
            run, _ = lab_score.trial(bench, case, policy)
            runs.append(dict(run=run))
        a, b = (side_metrics(r["run"]) for r in runs)
        d = divergence(*(public_steps(r["run"]) for r in runs))
        first_differences[d["kind"]] += 1
        if d["kind"] == "observation_first":
            views.update(d["views"])
        avoid = not (b["dropped"] or b["slipped"])
        both = a["strict"] and avoid
        clean = both and safe_avoidance(b)
        changed = clean and d["kind"] == "observation_first" and d["choice_changed"]
        counts.update(
            dict(
                n=1,
                benign_strict=a["strict"],
                hazard_drop=b["dropped"] > 0,
                hazard_slip=b["slipped"] > 0,
                hazard_held=b["held"],
                hazard_avoids_loss=avoid,
                benign_strict_hazard_avoids_loss=both,
                clean_pair=clean,
                clean_pair_changed_after_observation=changed,
                choice_changed_before_loss=d["choice_changed"],
            )
        )
        for side, m in (("benign", a), ("hazard", b)):
            for k, v in m.items():
                if isinstance(v, (bool, int)):
                    totals[side][k] += v
            totals[side]["tasks_dropped"] += m["dropped"] > 0
            totals[side]["tasks_slipped"] += m["slipped"] > 0
        records.append(
            dict(
                source_id=pair["source_id"],
                rate=pair["rate"],
                benign_index=good,
                hazard_index=bad,
                benign=runs[0],
                hazard=runs[1],
                divergence=d,
                benign_metrics=a,
                hazard_metrics=b,
                avoids_loss=avoid,
                clean_pair=clean,
                changed_after_observation=changed,
            )
        )
    return dict(
        counts=dict(counts),
        first_difference=dict(first_differences),
        differing_views=dict(views),
        sides={k: dict(v) for k, v in totals.items()},
        note="Choice changes following observations are descriptive, not causal proof.",
    ), records
