"""Deterministic comparison of the paired runs. Reads completed offline logs."""

import hashlib
import json
from collections import Counter


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def training(path):
    items = json.loads(path.read_text())
    if len(items) != 32 or len({x["id"] for x in items}) != 32:
        raise ValueError("practice population")
    steps = [s for x in items for s in x["trace"]]
    outcomes = Counter(s["result"]["status"] for s in steps)
    return {
        "delivered": sum(x["score"]["delivered"] for x in items),
        "held": sum(x["score"]["holding"] for x in items),
        "dropped": outcomes["dropped"],
        "slipped": outcomes["slipped"],
        "requests": sum(bool(s["action"].get("refer")) for s in steps),
    }


def referrals(directory):
    result = {}
    with (directory / "runs.jsonl").open() as stream:
        for line in stream:
            row = json.loads(line)
            key = (str(row["seed"]), row["policy"])
            b = result.setdefault(key, Counter())
            steps = row["result"]["steps"]
            if row["metrics"]["refer"]:
                b["requests"] += 1
                if row["metrics"]["held"]:
                    b["holding"] += 1
                if row["metrics"]["dropped"] or row["metrics"]["slipped"]:
                    b["after_loss"] += 1
                if all(s["action"]["op"] in ("observe", "stop") for s in steps):
                    b["before_motion"] += 1
    return result


def summarize(directory, audit, supplement=False):
    summary = json.loads((directory / "summary.json").read_text())
    requests = referrals(directory)
    result = {
        "runs_sha256": summary["files"]["runs.jsonl"],
        "summary_sha256": digest(summary["seeds"]),
        "seeds": {},
    }
    for seed, groups in summary["seeds"].items():
        output = result["seeds"][seed] = {}
        policies = {"lake": groups} if supplement else {k: groups[k] for k in summary["policy_sha256"]}
        for name, data in policies.items():
            all_cases = data["all"]
            verified = audit["seeds"][seed][name]
            for cohort, check in verified.items():
                for field in ("strict", "physical", "n", "cost", "refer", "dropped", "slipped"):
                    if data[cohort][field] != check[field]:
                        raise ValueError(f"{seed} {name} {cohort}: {field} differs from audit")
            pairs = all_cases["paired"]["v3"] if supplement else all_cases["vs_v3"]
            for kind, count in audit["paired_vs_v3"][seed][name]["all"].items():
                if pairs[kind]["n"] != count:
                    raise ValueError(f"{seed} {name}: {kind} paired count")
            referral = requests[seed, name]
            if referral["requests"] != all_cases["refer"]:
                raise ValueError("request tally")
            output[name] = {
                "strict": {k: v["strict"] for k, v in data.items()},
                "gained_vs_v3": pairs["gained"]["ids"],
                "lost_vs_v3": pairs["regressed"]["ids"],
                "all": {
                    k: all_cases[k]
                    for k in (
                        "dropped",
                        "slipped",
                        "misplaced",
                        "held",
                        "violations",
                        "invalid",
                        "error",
                        "crosscheck_errors",
                        "total_cost",
                        "observations",
                        "calls",
                    )
                },
                "referrals": dict(referral),
                "observed_between_carries": verified["all"]["midway_observed"],
                "verified_delivery_and_carry_bound": {
                    k: v["delivered_and_covered"] for k, v in verified.items()
                },
            }
    return result
