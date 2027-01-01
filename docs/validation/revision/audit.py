"""Independent offline audit of revision results; never loads either author."""
import hashlib
import json
from pathlib import Path
import random
import runpy
import sys
from collections import Counter
from fractions import Fraction

HERE = Path(__file__).resolve().parent
OLD = runpy.run_path(str(HERE.parent / "identification/audit.py"))
KEYS = ("xu", "xv", "x0", "yu", "yv", "y0")
NEW_SHA = "71edbf056aac5501784910578f72fb26a897031dc3515a9bd53f172eb2d2c74a"
LIMIT = range(-100, 101)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read_json(path):
    def unique(pairs):
        d = dict(pairs)
        require(len(d) == len(pairs), "duplicate key")
        return d
    return json.loads(path.read_text(), object_pairs_hook=unique)


def read_lines(path):
    def unique(pairs):
        d = dict(pairs)
        require(len(d) == len(pairs), "duplicate key")
        return d
    return [json.loads(line, object_pairs_hook=unique) for line in path.read_text().splitlines()]


def rng(*parts):
    digest = hashlib.sha256(repr(("revision-lab-2027-01", *parts)).encode()).digest()
    return random.Random(int.from_bytes(digest, "big"))


def predict(params, command):
    if params is None or command is None:
        return None
    u, v = command
    return [round(Fraction(params[k+"u"]*u + params[k+"v"]*v + params[k+"0"], 10000))
            for k in ("x", "y")]


def inside(command, lo, hi):
    return command is not None and all(lo <= v <= hi for v in command)


def reachable(position):
    # Test exact integer commands once per plant, then query the 9 by 9 tolerance box.
    return {tuple(position(u, v)) for u in LIMIT for v in LIMIT}


def feasible(points, target):
    x, y = target
    return any((a, b) in points for a in range(x-4, x+5) for b in range(y-4, y+5))


def check_command(cmd):
    return (isinstance(cmd, list) and len(cmd) == 2
            and all(type(v) is int and -100 <= v <= 100 for v in cmd))


def check_outcome(entry, target, position):
    cmd = entry["command"]
    require(cmd is None or check_command(cmd), "illegal command")
    if cmd is None:
        pos, error = None, None
    else:
        pos = position(*cmd)
        error = max(abs(a-b) for a,b in zip(pos, target))
    require(entry["position"] == pos and entry["error"] == error, "physical position or error")
    return error is not None and error <= 4


def old_records(directory):
    # Recheck all original measurements, commands and scores with the trusted audit.
    OLD["run"](directory)
    return [r for r in read_lines(directory / "episodes.jsonl") if r["kind"] == "regular"]


def verify_export(records):
    names = sorted(r["robot"] for r in records)
    aliases = [f"unit-{i:03d}" for i in range(len(names))]
    rng("aliases").shuffle(aliases)
    alias = dict(zip(names, aliases))
    failures = []
    for row in records:
        params = {k: row["params"][k] for k in KEYS}
        for i, entry in enumerate(row["results"]["candidate"]):
            cmd = entry["command"]
            if not inside(cmd, 15, 45):
                continue
            pos = [entry["position"][0]+12, entry["position"][1]]
            require(max(abs(a-b) for a,b in zip(pos, entry["target"])) > 4, "old failure")
            r = rng("noise", row["robot"], i)
            measured = [x + r.randint(-1, 1) for x in pos]
            failures.append(dict(robot=alias[row["robot"]], old_params=params,
                                 target=entry["target"], command=cmd,
                                 predicted=predict(params, cmd), measured=measured,
                                 conclusion="failure"))
    require(len(failures) == 22 and failures == read_json(HERE / "failures.json"), "public failures")
    return alias


GROUPS = {"original.clean": "clean", "original.changed": "changed",
          "fresh.clean": "clean", "fresh.changed": "changed",
          "fresh.shifted": "shifted", "fresh.negative": "negative"}
PROBES = [(0, 0), (90, 0), (-90, 0), (0, 90), (0, -90), (75, 75)]
WITNESSES = [(55, -45), (-55, 45)]


def nearest100(n):
    q, r = divmod(n, 100)
    return q + (r > 50 or (r == 50 and q % 2 != 0))


def position(p, u, v, condition):
    a,b,c,d,e,f = p
    x = nearest100(a*u + b*v + 100*e)
    y = nearest100(c*u + d*v + 100*f)
    if condition == "changed" and 15 <= u <= 45 and 15 <= v <= 45:
        x += 12
    if condition == "shifted" and 22 <= u <= 52 and 22 <= v <= 52:
        x += 12
    if condition == "negative" and 15 <= u <= 45 and 15 <= v <= 45:
        x -= 12
    return [x, y]


def base_measure(p, name, u, v, phase, index):
    x,y = OLD["truth"](p,u,v,"regular")
    r = OLD["rng"]("measurement", name, phase, index, u, v)
    return [u,v,x+r.randint(-1,1),y+r.randint(-1,1),r.randint(12,38)]


def measure_many(p, name, commands, condition, phase):
    seen = Counter()
    rows = []
    for cmd in commands:
        require(check_command(cmd), "measurement command")
        u,v = cmd
        key = tuple(cmd)
        x,y = position(p, u, v, condition)
        r = rng("measurement", name, phase, u, v, seen[key])
        rows.append([u,v,x+r.randint(-1,1),y+r.randint(-1,1)])
        seen[key] += 1
    return rows


EDGES = (13, 14, 15, 16, 44, 45, 46, 47)
FIT_POINTS = ([(t, 30) for t in EDGES] + [(30, t) for t in EDGES]
              + [(0,0), (30,30), (20,20), (40,40)])


def revised_predict(params, command):
    if params is None or command is None:
        return None
    u,v = command
    x,y = predict(params, command)
    if params["lo_u"] <= u <= params["hi_u"] and params["lo_v"] <= v <= params["hi_v"]:
        x += params["shift"]
    return [x,y]


def check_fit(base, rows, params):
    # Independently verify the reported rectangle against the measured sections.
    if base is None or base["bad"]:
        require(not rows and params is None, "unavailable base")
        return
    require([tuple(r[:2]) for r in rows] == FIT_POINTS, "fit design")
    residuals = []
    for u,v,x,y in rows:
        px,py = predict(base, (u,v))
        if abs(y-py) > 4:
            require(params is None, "fit y residual")
            return
        residuals.append(x-px)
    empty = [0,-1,0,-1,0]
    if all(abs(d) <= 4 for d in residuals):
        result = empty
    else:
        bounds = []
        for section in (residuals[:8], residuals[8:16]):
            active = [i for i,d in enumerate(section) if abs(d) > 6]
            if not active or active[0] == 0 or active[-1] == 7:
                require(params is None, "unbracketed boundary")
                return
            lo,hi = active[0],active[-1]
            if (EDGES[lo]-EDGES[lo-1] != 1 or EDGES[hi+1]-EDGES[hi] != 1
                    or active != list(range(lo, hi+1))):
                require(params is None, "boundary evidence")
                return
            bounds.extend((EDGES[lo], EDGES[hi]))
        inside = []
        for (u,v),d in zip(FIT_POINTS, residuals):
            if bounds[0] <= u <= bounds[1] and bounds[2] <= v <= bounds[3]:
                inside.append(d)
            elif abs(d) > 4:
                require(params is None, "outside residual")
                return
        if len(inside) < 3:
            require(params is None, "inside evidence")
            return
        shift = sorted(inside)[len(inside)//2]
        if abs(shift) <= 6 or any(abs(d-shift) > 3 for d in inside):
            require(params is None, "shift evidence")
            return
        result = bounds + [shift]
    require(params is not None and
            set(params) == set(KEYS) | {"bad","lo_u","hi_u","lo_v","hi_v","shift"},
            "fitted model fields")
    require(all(params[k] == base[k] for k in KEYS) and params["bad"] == 0,
            "base coefficients changed")
    require(result == [params[k] for k in ("lo_u","hi_u","lo_v","hi_v","shift")],
            "fitted rectangle or shift")


def gate(predictions, rows):
    require(len(predictions) == len(rows), "prediction count")
    for p in predictions:
        require(p is None or (isinstance(p, list) and len(p) == 2
                              and all(type(n) is int for n in p)), "prediction shape")
    if not rows or any(p is None for p in predictions):
        return "unknown"
    return "reject" if any(max(abs(p[i]-r[i+2]) for i in (0,1)) > 4
                           for p,r in zip(predictions, rows)) else "accept"


def old_gate(base, rows):
    if base is None:
        return "unknown"
    if base["bad"]:
        return "reject"
    g = gate([predict(base, r[:2]) for r in rows], rows)
    return g if len(rows) == 2 or g == "reject" else "unknown"


def outcome(entry, target, decision, p, condition, model, old=False):
    proposed, sent, pred = entry["proposed"], entry["command"], entry["predicted"]
    require(proposed is None or check_command(proposed), "proposed command")
    require(pred is None or (isinstance(pred, list) and len(pred) == 2
                              and all(type(n) is int for n in pred)), "target prediction")
    expected = predict(model, proposed) if old else revised_predict(model, proposed)
    require(pred == expected, "target prediction")
    if decision != "accept":
        require(proposed is None and pred is None, "closed gate proposal")
        reason = decision
    elif proposed is None or pred is None:
        reason = "unknown"
    elif max(abs(a-b) for a,b in zip(pred, target)) > 4:
        reason = "prediction_error"
    else:
        reason = None
    require(entry["reason"] == reason and sent == (proposed if reason is None else None),
            "send reason")
    success = check_outcome(entry, target, lambda u,v: position(p,u,v,condition))
    state = ("success" if success else "failure") if sent is not None else (
        "reject" if reason in ("reject", "prediction_error") else "unknown")
    require(entry["outcome"] == state, "outcome")
    return state


def verify_public(alias):
    names = {a: n for n, a in alias.items()}
    for number in (1, 2):
        queries = read_json(HERE / f"queries{number}.json")
        responses = read_json(HERE / f"responses{number}.json")
        require(len(queries) <= 32 and len(queries) == len(responses), "public budget")
        counts = Counter()
        for query, response in zip(queries, responses):
            name, u, v = query
            require(name in names and check_command([u,v]), "public query")
            key = (name,u,v)
            robot = names[name]
            x,y = position(OLD["machine"](robot), u,v,"changed")
            r = rng("measurement", robot, f"public.{number}", u,v,counts[key])
            counts[key] += 1
            require(response == [name,u,v,x+r.randint(-1,1),y+r.randint(-1,1)],
                    "public response")


def run(new_dir, old_dir):
    require((new_dir / "candidate-sha256.txt").read_text().strip() == NEW_SHA, "candidate digest")
    records = old_records(old_dir)
    verify_public(verify_export(records))
    old = {r["robot"]: r for r in records}
    episodes = read_lines(new_dir / "episodes.jsonl")
    require(len(episodes) == 216, "episode count")
    expected_summary = {}
    report = {}
    original_changed = Counter()
    cases = []
    common = {}
    for index, row in enumerate(episodes):
        group = list(GROUPS)[index // 36]
        i = index % 36
        original = group.startswith("original")
        name = f"new.{i}" if original else f"transfer.{i}"
        condition = GROUPS[group]
        require((row["group"], row["robot"]) == (group, name), "episode identity")
        p = OLD["machine"](name)
        if original:
            rec = old[name]
            base, fit, witness = rec["params"], rec["fit"], rec["witness"]
            targets = [r["target"] for r in rec["results"]["candidate"]]
            old_status = rec["gates"]["candidate"]
        else:
            fit = [base_measure(p, name, u, v, phase="fit", index=j)
                   for j,(u,v) in enumerate(PROBES)]
            witness = [base_measure(p, name, u, v, phase="witness", index=j)
                       for j,(u,v) in enumerate(WITNESSES)]
            base = row["base"]
            old_status = old_gate(base, witness)
            r = OLD["rng"]("targets", name)
            targets = [[r.randint(-55,55), r.randint(-55,55)] for _ in range(32)]
        require(row["base"] == base and row["base_fit"] == fit and row["base_witness"] == witness,
                "base records")
        require(row["old_gate"] == old_status, "old gate")
        if base is not None:
            require(set(base) == set(KEYS) | {"bad"} and all(type(v) is int for v in base.values()),
                    "base schema")
            bad = any(abs(predict(base, r[:2])[j]-r[j+2]) > 4 for r in fit for j in (0,1))
            require(base["bad"] == int(bad), "base residual")
        extra, params, nw = row["extra_fit"], row["params"], row["new_witness"]
        require(len(extra) <= 20 and (base is not None or not extra), "probe budget")
        require(all(len(r) == 4 for r in extra), "probe shape")
        require(extra == measure_many(p, name, [r[:2] for r in extra], condition, "extra_fit"),
                "extra measurements")
        require((len(nw) == 2 if params is not None else len(nw) == 0), "witness count")
        if params is not None:
            require(type(params) is dict and all(type(k) is str and type(v) is int
                    and -(2**31) <= v < 2**31 for k,v in params.items()), "parameter schema")
        check_fit(base, extra, params)
        wcmd = [r[:2] for r in nw]
        require(wcmd == ([[22,26],[38,34]] if params is not None else []), "witness design")
        require(len({tuple(c) for c in wcmd}) == len(wcmd)
                and not ({tuple(c) for c in wcmd} & {tuple(r[:2]) for r in fit+witness+extra}),
                "witness reused")
        require(nw == measure_many(p, name, wcmd, condition, "extra_witness"), "witness measurement")
        wp, op = row["witness_predictions"], row["old_witness_predictions"]
        require(wp == [revised_predict(params, q) for q in wcmd]
                and op == [revised_predict(params, r[:2]) for r in witness],
                "witness predictions")
        checks = [gate(wp, nw), gate(op, witness)]
        if params is None:
            require(all(v is None for v in op), "absent fit prediction")
        status = ("reject" if "reject" in checks else
                  "unknown" if params is None or "unknown" in checks else "accept")
        require(row["new_gate"] == status, "new gate")
        key = ("original" if original else "fresh", name)
        fixed = (base, fit, witness, targets)
        if key in common:
            require(common[key] == fixed, "unpaired conditions")
        else:
            common[key] = fixed
        entries = row["targets"]
        require([e["target"] for e in entries] == targets, "target set")
        points = reachable(lambda u,v: position(p,u,v,condition))
        stats = expected_summary.setdefault(group, {"old": Counter(), "new": Counter(), "paired": Counter()})
        grid = report.setdefault(group, {"targets": 0, "feasible": 0, "infeasible": 0,
                                         "old": Counter(), "new": Counter(), "paired": Counter()})
        for method, decision in (("old", old_status), ("new", status)):
            c = stats[method]
            c["machines"] += 1
            c["gate_"+decision] += 1
            c["targets"] += len(entries)
            c["extra_fit_reads"] += len(extra) if method == "new" else 0
            c["extra_witness_reads"] += len(nw) if method == "new" else 0
        machine_states = {"old": set(), "new": set()}
        recovered = regressed = False
        for j, e in enumerate(entries):
            target = e["target"]
            possible = feasible(points, target)
            grid["targets"] += 1
            grid["feasible" if possible else "infeasible"] += 1
            states = {}
            for method, decision, model in (("old", old_status, base), ("new", status, params)):
                state = outcome(e[method], target, decision, p, condition, model, method == "old")
                require(possible or state != "success", "unreachable success")
                stats[method][state] += 1
                grid[method][state] += 1
                states[method] = state
                machine_states[method].add(state)
            a,b = states["old"] == "success", states["new"] == "success"
            recovered |= not a and b
            regressed |= a and not b
            stats["paired"]["recovered"] += not a and b
            stats["paired"]["regressed"] += a and not b
            grid["paired"]["recovered"] += not a and b
            grid["paired"]["regressed"] += a and not b
            if original:
                prev = old[name]["results"]["candidate"][j]
                require(e["old"]["command"] == prev["command"], "original old command")
                if condition == "changed" and inside(prev["command"], 15, 45):
                    require(states["old"] == "failure", "original 22 failure")
                    original_changed["total"] += 1
                    original_changed["feasible" if possible else "infeasible"] += 1
                    original_changed["new_"+states["new"]] += 1
                    cases.append(dict(robot=name, index=j, target=target, feasible=possible,
                                      old=e["old"], new=e["new"]))
        for method in ("old", "new"):
            for state in ("success", "failure", "reject", "unknown"):
                stats[method]["machines_with_"+state] += state in machine_states[method]
        stats["paired"]["recovered_machines"] += recovered
        stats["paired"]["regressed_machines"] += regressed
    require(original_changed["total"] == 22, "original failure denominator")
    require(expected_summary == read_json(new_dir / "summary.json"), "summary mismatch")
    return {"groups": report, "original_22": original_changed,
            "index_basis": 0, "cases": cases}


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: audit.py NEW_RESULT_DIRECTORY OLD_RESULT_DIRECTORY")
    try:
        print(json.dumps(run(Path(sys.argv[1]), Path(sys.argv[2])), indent=2))
    except (ValueError, KeyError, TypeError, IndexError, OSError) as exc:
        sys.exit(f"audit failed: {exc}")
