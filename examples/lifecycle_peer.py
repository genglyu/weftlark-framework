"""Independent Use 1, Use 2 and Membership 1 peer. Python 3.10+ and protocol files only."""

import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "protocol"
USE, USE2, MEMBERS = (
    json.loads((ROOT / path).read_text())
    for path in (
        "profiles/execution/use-v1.json",
        "profiles/execution/use-v2.json",
        "profiles/runtime/membership-v1.json",
    )
)


def require(ok):
    if not ok:
        raise ValueError("invalid record")


def unique(pairs):
    obj = dict(pairs)
    require(len(pairs) == len(obj))
    return obj


def identity(obj):
    return hashlib.sha256(
        json.dumps(obj, separators=(",", ":"), sort_keys=True).encode()
    ).hexdigest()


def token(text):
    return isinstance(text, str) and re.fullmatch("[A-Za-z0-9_.-]+", text)


def validate(spec, kind, x):
    if kind.endswith("|null"):
        if x is not None:
            validate(spec, kind[:-5], x)
    elif kind in ("grade", "operation"):
        require(
            isinstance(x, str)
            and x in (("pass", "fail", "unknown") if kind == "grade" else spec["operations"])
        )
    elif kind == "token":
        require(token(x))
    elif kind == "digest":
        require(isinstance(x, str) and re.fullmatch("[0-9a-f]{64}", x))
    elif kind == "positive":
        require(type(x) is int and 0 < x < 2**32)
    elif kind == "bool":
        require(type(x) is bool)
    elif kind == "ns":
        require(isinstance(x, str) and re.fullmatch("0|[1-9][0-9]{0,18}", x) and int(x) < 2**63)
    elif kind.endswith("[]"):
        require(type(x) is list)
        for item in x:
            validate(spec, kind[:-2], item)
    elif kind.startswith("map<"):
        require(type(x) is dict)
        for key, value in x.items():
            require(token(key))
            validate(spec, kind[4:-1], value)
    elif kind in spec:
        require(type(x) is dict)
        fields = spec[kind]
        if kind == "event":
            validate(spec, "operation", x.get("op"))
            fields = fields | spec["operations"][x["op"]]
        require(x.keys() == fields.keys())
        for key, ty in fields.items():
            validate(spec, ty, x[key])
    else:
        require(isinstance(x, str) and x in kind.split("|"))


def use(data):
    return _use(data, USE)


def use2(data):
    return _use(data, USE2)


def _guard_reason(rule, seal, report, now, latest):
    if report is None:
        return "guard_missing"
    if report["seal"] != seal:
        return "guard_changed"
    if report["intact"] == "fail":
        return "guard_lost"
    if report["basis"] == "directory":
        return "guard_indirect"
    if not (
        rule["since_ns"] == report["from_ns"]
        and int(report["from_ns"]) <= now == int(report["through_ns"])
    ):
        return "guard_gap"
    if report["intact"] != "pass":
        return "guard_unknown"
    end = report["protected_until_ns"]
    if rule["mode"] == "atomic":
        if latest != now or end is not None:
            return "guard_uncovered"
    elif end is None or int(end) <= latest:
        return "guard_uncovered"
    return None


def _use(data, schema):
    validate(schema, "input", data)
    intent = data["intent"]
    start, expiry = int(intent["accepted_ns"]), int(intent["expires_ns"])
    bound = min(expiry, int(intent["plan_until_ns"]))
    tick, period = int(intent["tick_ns"]), int(intent["watch_ns"])
    keys = intent["requirements"]
    running = {key for key, r in keys.items() if r["phase"] == "continuous"}
    require(start < expiry <= int(intent["deadline_ns"]) and tick and period and running)
    require(all(int(r["ttl_ns"]) for r in keys.values()))
    guards = intent.get("guards", {})
    if schema is USE2:
        require("authority" in guards)
        require(int(guards["authority"]["since_ns"]) == start)
        require(guards["authority"]["mode"] != "invariant")
        require(all(int(r["since_ns"]) < expiry for r in guards.values()))
    for n, check in enumerate([data["first"], *data["watch"]]):
        require(check["facts"].keys() <= (running if n else keys.keys()))
        if schema is USE2:
            require(check["coverage"].keys() <= guards.keys())
        for fact in check["facts"].values():
            require(len({fact[k] is None for k in ("lower_ns", "upper_ns", "mapping")}) == 1)

    pin = identity(intent)
    seals = {name: identity(dict(guard=name, intent=pin)) for name in guards}
    first, actual = data["first"], data["actual"]

    def review(check, previous=None, last=None, until=None):
        now = int(check["at_ns"])
        opened = start <= now < expiry

        def result(reason, condition=None, next_ns=None):
            grade = next(k for k, rs in schema["reasons"].items() if reason in rs)
            return dict(
                open=opened, verdict=grade, reason=reason, condition=condition, next_ns=next_ns
            )

        initial = previous is None
        if not initial:
            if until is None:
                return result("inactive")
            if now < last:
                return result("clock_regression")
        if not opened:
            return result("closed")
        if check["current"] is None:
            return result("unbound")
        if check["current"] != pin:
            return result("replaced")
        if check["authority"] != "pass":
            return result("revoked" if check["authority"] == "fail" else "authority_unknown")
        if check["bound_ns"] is None:
            return result("unbounded")
        cost = int(check["bound_ns"])
        latest = now + cost
        end = latest + tick if initial else latest
        if not initial and latest >= int(until):
            return result("gap")
        if end >= bound:
            return result("expired")
        if cost >= period:
            return result("gap")
        refusals = []
        for name, rule in guards.items():
            issue = _guard_reason(rule, seals[name], check["coverage"].get(name), now, latest)
            if issue is not None:
                refusals.append((issue not in schema["reasons"]["fail"], name, issue))
        if refusals:
            _, name, issue = min(refusals)
            return result(issue, name)
        horizons = [bound, now + period]
        for name in sorted(keys if initial else running):
            r = keys[name]
            f = check["facts"].get(name)
            if f is None:
                return result("missing", name)
            if f["mapping"] != r["mapping"]:
                return result("untrusted_time", name)
            lo, hi, arrived, stop = (
                int(f[k]) for k in ("lower_ns", "upper_ns", "arrived_ns", "until_ns")
            )
            if not start <= lo <= hi <= arrived <= now:
                return result("unavailable", name)
            if not initial:
                old = previous["facts"][name]
                same = (
                    f["sample"] == old["sample"]
                    and stop <= int(old["until_ns"])
                    and all(
                        f[k] == old[k]
                        for k in ("lower_ns", "upper_ns", "arrived_ns", "evidence")
                    )
                )
                fresh = (
                    f["sample"] > old["sample"]
                    and f["evidence"] != old["evidence"]
                    and lo > int(old["lower_ns"])
                    and arrived >= int(old["arrived_ns"])
                )
                if not (same or fresh):
                    return result("replay", name)
            if f["state"] != "pass":
                return result("blocked" if f["state"] == "fail" else "unproved", name)
            horizon = min(lo + int(r["ttl_ns"]), stop)
            if (end if name in running else latest) >= horizon:
                return result("stale", name)
            if name in running:
                horizons.append(horizon)
        return result("ok", next_ns=str(min(horizons)))

    verdict = review(first)
    if actual is None:
        why = "unobserved"
    elif actual["intent"] != pin:
        why = "unrelated"
    elif not actual["written"]:
        why = "withheld"
    elif verdict["reason"] != "ok":
        why = "denied"
    elif actual["at_ns"] is None:
        why = "untimed"
    elif not 0 <= int(actual["at_ns"]) - int(first["at_ns"]) <= int(first["bound_ns"]):
        why = "outside_bound"
    else:
        why = {"pass": "confirmed", "fail": "interrupted", "unknown": "unverified"}[
            actual["intact"]
        ]
    state = next(k for k, rs in schema["write_reasons"].items() if why in rs)
    last, until = (
        (int(actual["at_ns"]), verdict["next_ns"]) if why == "confirmed" else (0, None)
    )
    monitors, previous = [], first
    for check in data["watch"]:
        response = review(check, previous, last, until)
        monitors.append(response)
        last, until, previous = int(check["at_ns"]), response["next_ns"], check
    return dict(error=None, first=verdict, actual=dict(state=state, reason=why), watch=monitors)


def membership(data, *, snapshots=None):
    """Replay one domain. Optionally retain post-event states for a small offline log."""
    validate(MEMBERS, "input", data)
    require(data["events"])
    for event in data["events"]:
        if event["op"] == "bind":
            s = event["selection"]
            require(s["members"] and sorted(set(s["claims"])) == s["claims"])
    scope = identity(data["scope"])
    present, high, retiring, jobs, used = {}, {}, {}, {}, set()
    now = 0

    def available():
        return {k: v["incarnation"] for k, v in present.items() if not v["drain"]}

    def held():
        return {key: job for job, plan in jobs.items() for key in plan["claims"]}

    def horizon(job):
        plan = jobs[job]
        return str(min(int(plan["until_ns"]), *(present[k]["end"] for k in plan["members"])))

    def expire():
        for k in list(present):
            if present[k]["end"] <= now:
                del present[k]
        for job, s in jobs.items():
            if int(s["until_ns"]) <= now or s["members"].keys() - present.keys():
                retiring.setdefault(job, now)

    def apply(event):
        nonlocal now
        op = event["op"]
        if event["scope"] != scope:
            return "wrong_scope", None
        if int(event["at_ns"]) < now:
            return "clock_regression", None
        now = int(event["at_ns"])
        expire()
        if op in ("join", "leave", "renew", "drain"):
            name, incarnation = event["member"], event["incarnation"]
            if op == "join":
                if incarnation <= high.get(name, 0):
                    return "stale", None
                if name in present:
                    return "present", None
                if int(event["until_ns"]) <= now:
                    return "expired", None
                high[name] = incarnation
                present[name] = dict(
                    incarnation=incarnation,
                    manifest=event["manifest"],
                    drain=False,
                    end=int(event["until_ns"]),
                )
            elif name not in present or high[name] != incarnation:
                return "stale", None
            elif op == "renew":
                if present[name]["drain"]:
                    return "draining", None
                if int(event["until_ns"]) <= present[name]["end"]:
                    return "not_extended", None
                present[name]["end"] = int(event["until_ns"])
            elif op == "leave":
                del present[name]
                expire()
            else:
                present[name]["drain"] = True
        elif op == "bind":
            plan = event["selection"]
            job = plan["job"]
            if plan["scope"] != scope:
                return "wrong_scope", None
            if job in used:
                return "reused", None
            if int(plan["until_ns"]) <= now:
                return "expired", None
            ready = available()
            if any(
                ready.get(k) != v["incarnation"] or present[k]["manifest"] != v["manifest"]
                for k, v in plan["members"].items()
            ):
                return "unavailable", None
            if held().keys() & set(plan["claims"]):
                return "busy", None
            jobs[job] = plan
            used.add(job)
            return "ok", horizon(job)
        elif op != "tick":
            job = event["job"]
            if job not in jobs or event["pin"] != identity(jobs[job]):
                return "unrelated", None
            if op == "release":
                if job not in retiring:
                    return "active", None
                if event["members"].keys() != jobs[job]["members"].keys() or event[
                    "claims"
                ].keys() != set(jobs[job]["claims"]):
                    return "incomplete", None
                if event["clear"] != "pass" or not (
                    retiring[job] < int(event["sampled_ns"]) <= now < int(event["until_ns"])
                ):
                    return "unproved", None
                del jobs[job], retiring[job]
            elif job in retiring:
                return "retiring", None
            elif op == "retire":
                retiring[job] = now
            else:
                return "ok", horizon(job)
        return "ok", None

    results = []
    for event in data["events"]:
        old = set(retiring)
        code, until = apply(event)
        results.append(dict(code=code, retired=sorted(retiring.keys() - old), until_ns=until))
        if snapshots is not None:
            snapshots.append(
                dict(
                    available=available(),
                    active=sorted(jobs.keys() - retiring.keys()),
                    retiring=sorted(retiring),
                    held=held(),
                )
            )
    return dict(
        error=None,
        results=results,
        available=available(),
        active=sorted(jobs.keys() - retiring.keys()),
        retiring=sorted(retiring),
        held=held(),
    )


def reply(profile, line):
    review, spec, error = {
        "use": (use, USE, "invalid_use"),
        "use2": (use2, USE2, "invalid_use"),
        "membership": (membership, MEMBERS, "invalid_membership"),
    }[profile]
    try:
        data = json.loads(line.decode("utf-8"), object_pairs_hook=unique)
        return review(data)
    except (ValueError, RecursionError):
        response = dict.fromkeys(spec["output"])
        response["error"] = error
        return response


if __name__ == "__main__":
    if sys.argv[1:] not in (["use"], ["use2"], ["membership"]):
        raise SystemExit("usage: lifecycle_peer.py use|use2|membership")
    for raw in sys.stdin.buffer:
        print(json.dumps(reply(sys.argv[1], raw), separators=(",", ":")), flush=True)
