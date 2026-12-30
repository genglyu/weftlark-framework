"""Independent Capability 1 reference checker. Offline data only.

The deployment path uses Rust. This implementation uses a frontier of pending
branches and explicit subtree-end markers to check recorded decisions.
"""

import re
import sys
from collections import defaultdict

from .lock import DIGEST, TOKEN, canonical, digest, parse

KINDS = {"sensor", "actuator", "service", "adapter", "memory", "behavior"}
FIELDS = "interface revision mode frame unit result on_loss schema".split()
MAX = 2**63 - 1


def identity(value):
    return digest(canonical(value))


def _test(ok):
    if not ok:
        raise ValueError("invalid_capability")


def _fields(obj, names):
    _test(isinstance(obj, dict) and obj.keys() == set(names.split()))


def _token(v):
    _test(isinstance(v, str) and TOKEN.fullmatch(v))


def _id(v):
    _test(isinstance(v, str) and DIGEST.fullmatch(v))


def _time(value):
    _test(isinstance(value, str) and re.fullmatch(r"0|[1-9][0-9]{0,18}", value))
    _test(int(value) <= MAX)
    return int(value)


def _count(value):
    _test(type(value) is int and 0 < value < 2**32)


def _tokens(seq):
    _test(isinstance(seq, list))
    for key in seq:
        _token(key)
    _test(seq == sorted(set(seq)))


def _mapping(obj):
    _test(isinstance(obj, dict))
    for key, value in obj.items():
        _token(key)
        yield key, value


def _limits(obj):
    for _, item in _mapping(obj):
        _test(isinstance(item, list) and len(item) == 3)
        unit, lo, hi = item
        _token(unit)
        _test(type(lo) is int and type(hi) is int and -(2**31) <= lo <= hi < 2**31)


def _endpoint(obj):
    port = obj["port"]
    _fields(port, " ".join(FIELDS))
    for key in FIELDS[:-1]:
        _token(port[key])
    _id(port["schema"])
    _test(_time(obj["period_ns"]) > 0)


def _need(obj):
    _fields(obj, "port kinds period_ns within_ns limits")
    _endpoint(obj)
    _tokens(obj["kinds"])
    _test(obj["kinds"] and set(obj["kinds"]) <= KINDS)
    _time(obj["within_ns"])
    _limits(obj["limits"])


def _offer(obj):
    _fields(
        obj,
        "kind port entry implementation calibration selection period_ns delay_ns rated resources requires",
    )
    _endpoint(obj)
    kind = obj["kind"]
    _test(isinstance(kind, str) and kind in KINDS)
    _token(obj["entry"])
    _id(obj["implementation"])
    if kind in ("sensor", "actuator") or obj["calibration"] is not None:
        _id(obj["calibration"])
    if kind == "memory":
        _id(obj["selection"])
    else:
        _test(obj["selection"] is None)
    _time(obj["delay_ns"])
    _limits(obj["rated"])
    _tokens(obj["resources"])
    for _, need in _mapping(obj["requires"]):
        _need(need)
    if kind in ("sensor", "actuator"):
        _test(not obj["requires"])
    if kind == "actuator":
        _test(obj["resources"])
    if kind == "adapter":
        _test(obj["requires"])


def _validate(data):
    _fields(data, "capability scope at_ns goal offers checks busy budget")
    _test(data["capability"] == "1")
    s = data["scope"]
    _fields(s, "world host clock epoch context")
    _test(s["world"] in ("simulation", "physical"))
    _token(s["host"])
    _token(s["clock"])
    _count(s["epoch"])
    _id(s["context"])
    _time(data["at_ns"])
    _count(data["budget"])
    _tokens(data["busy"])
    _need(data["goal"])
    for _, obj in _mapping(data["offers"]):
        _offer(obj)
    for name, proof in _mapping(data["checks"]):
        _test(name in data["offers"])
        _fields(proof, "scope offer selection from_ns until_ns status evidence available")
        for key in ("scope", "offer", "evidence"):
            _id(proof[key])
        if proof["selection"] is not None:
            _id(proof["selection"])
        _test(proof["status"] in ("pass", "fail", "unknown"))
        _test(_time(proof["from_ns"]) < _time(proof["until_ns"]))
        _limits(proof["available"])


def _covers(ranges, target):
    for key, (unit, a, b) in target.items():
        if key not in ranges:
            return False
        actual, lo, hi = ranges[key]
        if unit != actual or not (lo <= a and b <= hi):
            return False
    return True


def _qualification(name, offer, check, scope, now):
    if not check or check["status"] != "pass":
        return "unchecked"
    if check["offer"] != identity(dict(id=name, offer=offer)):
        return "changed"
    if check["scope"] != scope:
        return "wrong_scope"
    if check["selection"] != offer["selection"]:
        return "unselected"
    if not int(check["from_ns"]) <= now < int(check["until_ns"]):
        return "expired"
    if not _covers(offer["rated"], check["available"]):
        return "limits"
    return None


def _error(code, reasons=()):
    return dict(error=code, reasons=sorted(reasons), plan=None, plan_id=None)


def _walk(data):
    offers, checks = data["offers"], data["checks"]
    scope = identity(data["scope"])
    budget, now = data["budget"], int(data["at_ns"])
    index, refused = defaultdict(list), {}
    for name, item in sorted(offers.items()):
        index[canonical(item["port"])].append(name)
        refused[name] = _qualification(name, item, checks.get(name), scope, now)

    def options(need):
        return (n for n in index[canonical(need["port"])] if offers[n]["kind"] in need["kinds"])

    # A None task closes one subtree. Each open entry keeps the local
    # delay at its start, so later siblings cannot consume its budget.
    goal = data["goal"]
    todo, opened, chosen = [goal], [], []
    used, delay, until = set(data["busy"]), 0, MAX
    reasons, alternatives = set(), []
    best, tied = None, False
    while True:
        while todo and todo[-1] is None:
            todo.pop()
            opened.pop()
        if todo:
            need = todo.pop()
            candidates = options(need)
            first = next(candidates, None)
            if first is None:
                reasons.add("missing")
            else:
                alternatives.append(
                    (need, first, candidates, todo, opened, chosen, used, delay, until)
                )
        elif best is None or delay < best[0]:
            best, tied = (delay, until, chosen), False
        elif delay == best[0]:
            tied = True

        while alternatives:
            need, name, candidates, todo, opened, chosen, used, delay, until = (
                alternatives.pop()
            )
            if budget == 0:
                return _error("budget_exhausted")
            budget -= 1
            remaining = next(candidates, None)
            if remaining is not None:
                alternatives.append(
                    (need, remaining, candidates, todo, opened, chosen, used, delay, until)
                )
            offer = offers[name]
            total = delay + int(offer["delay_ns"])
            nodes = opened + [(name, need, delay)]
            if any(key == name for key, _, _ in opened):
                reasons.add("cycle")
            elif refused[name]:
                reasons.add(refused[name])
            elif not _covers(checks[name]["available"], need["limits"]):
                reasons.add("limits")
            elif used.intersection(offer["resources"]):
                reasons.add("busy")
            elif any(int(offer["period_ns"]) > int(n["period_ns"]) for _, n, _ in nodes):
                reasons.add("period")
            elif any(total - start > int(n["within_ns"]) for _, n, start in nodes):
                reasons.add("delay")
            elif now + total >= min(until, int(checks[name]["until_ns"])):
                reasons.add("expired")
            else:
                req = offer["requires"]
                todo = todo + [None] + [req[k] for k in sorted(req, reverse=True)]
                opened, chosen = nodes, chosen + [name]
                used = used.union(offer["resources"])
                delay, until = total, min(until, int(checks[name]["until_ns"]))
                break
        else:
            break

    if best is None:
        return _error("unavailable", reasons)
    if tied:
        return _error("ambiguous")
    delay, until, chosen = best
    steps = [
        dict(provider=n, offer=checks[n]["offer"], proof=identity(checks[n])) for n in chosen
    ]
    plan = dict(
        capability="1",
        scope=scope,
        goal=identity(goal),
        steps=steps,
        delay_ns=str(delay),
        until_ns=str(until),
    )
    return dict(error=None, reasons=[], plan=plan, plan_id=identity(plan))


def resolve(snapshot):
    """Audit a decoded JSON snapshot. Use reply for untrusted JSON bytes."""
    if isinstance(snapshot, dict) and isinstance(snapshot.get("capability"), str):
        if snapshot["capability"] != "1":
            return _error("unsupported_capability")
    try:
        _validate(snapshot)
    except ValueError:
        return _error("invalid_capability")
    return _walk(snapshot)


def reply(data):
    try:
        return resolve(parse(data))
    except (ValueError, RecursionError):
        return _error("invalid_capability")


if __name__ == "__main__":
    for line in sys.stdin.buffer:
        print(canonical(reply(line)).decode("ascii"), flush=True)
