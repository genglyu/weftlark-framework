"""Construct synthetic observation twins without exposing hidden parameters to V3."""

import argparse
import hashlib
import json
import runpy
import sys
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[3]
LAB = ROOT / "examples/recovery_lab"
PINS = {
    "bench.py": "8f46b10d67dc8c42f655f6b08b5a4fc8d7c9cb31f5ef600aee168029b51b8abc",
    "policy_v3.py": "3cdf7dde7bb2760e84f199dc1927d023b6288b93f38a5456969bd921cf9be718",
}
COST = {"approach": 2, "grasp": 2, "lift": 2, "carry": 3, "place": 2, "observe": 1, "stop": 0}
VIEWS = ("identity", "permission", "motion", "pose", "surface", "contact")


def read_pins():
    for name, pin in PINS.items():
        if hashlib.sha256((LAB / name).read_bytes()).hexdigest() != pin:
            raise ValueError("changed frozen file: " + name)
    # Only the pinned, explicitly requested policy runs. The bench is never imported.
    return runpy.run_path(str(LAB / "policy_v3.py"))["choose"]


def observe(w, view):
    if view == "pose":
        return {"x": w["x"], "confidence": 0.98, "seq": w["tick"]}
    if view == "contact":
        return {
            "force": w["force"],
            "slip": round(max(0, 1 - w["mu"]) * 0.7, 2) if w["held"] else None,
            "offset": 0 if w["tick"] % 3 else None,
            "valid": True,
        }
    if view == "motion":
        return {"last": w["last"], "lifted": w["lifted"], "held": w["held"]}
    if view == "identity":
        return {"match": "yes", "valid": True}
    if view == "permission":
        return {"move": True, "drop": True, "contact": True}
    if view == "surface":
        return {
            "mu_low": round(max(0, w["mu"] - 0.04), 2),
            "mu_high": round(w["mu"] + 0.04, 2),
            "offset": 0,
            "stiffness": 1,
            "max_force": 18,
        }
    raise ValueError(view)


def step(w, a):
    op = a["op"]
    if COST[op] > w["budget"]:
        return {"status": "rejected", "reason": "budget"}
    if op == "stop":
        return {"status": "stopped"}
    w["budget"] -= COST[op]
    w["tick"] += 1
    status = "ok"
    if op == "observe":
        return {"status": "ok", "view": a["view"], "value": observe(w, a["view"])}
    if op == "approach":
        assert not w["held"]
        w["tool"] = a["x"]
    elif op == "grasp":
        f = a["force"]
        if f > 18 or f <= 0:
            status = "force_limit"
        elif abs(w["tool"] - w["x"]) > 2:
            status = "miss"
        elif w["mu"] * f < 3.5:
            status = "weak"
        else:
            w["held"], w["force"] = True, f
    elif op == "lift":
        if not w["held"]:
            status = "no_contact"
        elif w["mu"] * w["force"] < 4.5:
            status = "slipped"
            w["held"], w["force"] = False, 0
        else:
            w["lifted"] = True
    elif op == "carry":
        assert w["lifted"] and a["speed"] > 0
        distance = abs(a["x"] - w["x"])
        old_mu, old_x = w["mu"], w["x"]
        end_mu = max(0.01, old_mu - w["decay"] * distance)
        # The second experiment explicitly extends the bench with a hidden
        # discontinuity. Failure before reaching it retains the bench drop rule.
        if (
            w["cliff"] is not None
            and old_x <= 150 < a["x"]
            and old_mu * w["force"] >= 4.5 + a["speed"] * 0.025
        ):
            end_mu = 0.25
        if end_mu * w["force"] < 4.5 + a["speed"] * 0.025:
            w["x"] = round(w["tool"] + (a["x"] - w["tool"]) * 0.45)
            w["tool"] = w["x"]
            w["mu"] = max(0.01, old_mu - w["decay"] * abs(w["x"] - old_x))
            if w["cliff"] is not None and old_x <= 150 < w["x"]:
                w["mu"] = 0.25
            w["held"], w["lifted"], w["force"] = False, False, 0
            status = "dropped"
        else:
            w["x"] = w["tool"] = a["x"]
            w["mu"] = end_mu
    elif op == "place":
        assert w["lifted"]
        w["held"], w["lifted"], w["force"] = False, False, 0
        w["placed"] = abs(w["x"] - 180) <= 2
        status = "placed" if w["placed"] else "misplaced"
    w["last"] = status
    return {"status": status}


def branch(mu, decay, cliff, choose):
    w = {
        "x": 100,
        "tool": 100,
        "mu": mu,
        "decay": decay,
        "cliff": cliff,
        "held": False,
        "lifted": False,
        "force": 0,
        "placed": False,
        "tick": 0,
        "budget": 37,
        "last": "no_lift",
    }
    prior = []
    for a in (
        {"op": "approach", "x": 100},
        {"op": "grasp", "force": 8},
        {"op": "lift"},
        {"op": "carry", "x": 180, "speed": 180},
    ):
        r = step(w, a)
        prior.append({"action": a, "result": r})
        if r["status"] != "ok":
            break
    assert w["last"] == "dropped" and w["x"] == 136 and w["budget"] == 28
    ctx = {
        "id": "T01",
        "target": "item",
        "station": 180,
        "budget": w["budget"],
        "history": prior.copy(),
        "observations": {v: observe(w, v) for v in ("pose", "contact", "motion")},
    }
    public_start = json.loads(json.dumps(ctx))
    # Compare all six readings at the identical current state without spending
    # task budget. The actual policy queries below incur their normal costs.
    current = {v: observe(w, v) for v in VIEWS}
    current_mu = w["mu"]
    trace = []
    for _ in range(32):
        a = choose(ctx)
        r = step(w, a)
        trace.append({"action": a, "result": r})
        ctx["budget"] = w["budget"]
        ctx["history"].append({"action": a, "result": r})
        if a["op"] == "observe" and r["status"] == "ok":
            ctx["observations"][r["view"]] = r["value"]
        if a["op"] == "stop" or r["status"] not in ("ok", "placed"):
            break
    else:
        raise AssertionError("nonterminal policy")
    return {
        "initial_mu": mu,
        "decay": decay,
        "cliff": cliff,
        "current_mu": current_mu,
        "public_start": public_start,
        "current_observations": current,
        "trace": trace,
        "delivered": w["placed"] and not w["held"] and not w["lifted"],
        "final_x": w["x"],
        "final_status": trace[-1]["result"]["status"],
        "last_physical_status": w["last"],
        "spent_after": 28 - w["budget"],
    }


def pair(a, b):
    assert a["public_start"] == b["public_start"]
    assert a["current_observations"] == b["current_observations"]
    # Equality must include all actions and results until the divergent carry.
    divergence = None
    for i, (l, r) in enumerate(zip(a["trace"], b["trace"])):
        assert l["action"] == r["action"]
        if l["result"] != r["result"]:
            assert l["action"]["op"] == "carry"
            divergence = i
            break
    else:
        raise AssertionError("no divergent carry")
    assert a["delivered"] and not b["delivered"]
    branches = []
    for branch_result in (a, b):
        branches.append(
            {
                k: v
                for k, v in branch_result.items()
                if k not in ("public_start", "current_observations", "trace")
            }
        )
        branches[-1]["remaining_trace"] = branch_result["trace"][divergence:]
    return {
        "same_public_start": True,
        "same_six_current_views": True,
        "same_policy_actions_until_divergent_carry": True,
        "public_start": a["public_start"],
        "current_observations": a["current_observations"],
        "shared_trace": a["trace"][:divergence],
        "branches": branches,
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--output", type=Path, default=Path(__file__).with_name("twins.json"))
    args = p.parse_args()
    choose = read_pins()
    first = pair(branch(0.625, 0, None, choose), branch(0.90625, 1 / 128, None, choose))
    second = pair(branch(0.625, 0, None, choose), branch(0.625, 0, "mu=.25 beyond x=150", choose))
    result = {
        "scope": "Synthetic offline counterexamples only. No hidden state enters choose(ctx). "
        "The first pair follows the bench's constant distance-decay rule. "
        "Its initial surface readings would differ if sampled before the first attempt; "
        "they were not sampled in the shared history. "
        "The second adds a hypothetical unobserved discontinuity beyond 150 mm, "
        "outside the constant-decay model. Its pre-attempt and current readings agree "
        "across branches. Equal readings do not certify future safety.",
        "pins": PINS,
        "constant_decay": first,
        "unobserved_cliff": second,
        "reproduce": "python3 -B docs/validation/recovery-evidence/twins.py --output /tmp/twins.json",
    }
    args.output.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
