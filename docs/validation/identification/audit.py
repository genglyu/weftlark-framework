"""Independent audit of the frozen synthetic slide run. No candidate execution."""
import hashlib
import json
import random
import sys
from fractions import Fraction as F
from pathlib import Path

SEED = 731947
SHA = "a6c06cafc4786bedc11dc51d9aec4cfa91917f5c16877c853054f67c07571724"
KINDS = ["regular"] * 36 + ["nonlinear"] * 8 + ["collinear"] * 4 + ["missing"] * 4 + ["disputed"] * 4
PROBES = [(0, 0), (90, 0), (-90, 0), (0, 90), (0, -90), (75, 75)]
WITNESSES = [(55, -45), (-55, 45)]
METHODS = ("candidate", "direct", "bias", "source")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def rng(*parts):
    digest = hashlib.sha256(repr((SEED, *parts)).encode()).digest()
    return random.Random(int.from_bytes(digest, "big"))


def machine(name):
    r = rng("machine", name)
    return (r.randint(82, 118), r.choice((-1, 1)) * r.randint(10, 27),
            r.choice((-1, 1)) * r.randint(10, 27), r.randint(82, 118),
            r.randint(-16, 16), r.randint(-16, 16))


def truth(p, u, v, kind):
    a, b, c, d, e, f = p
    x, y = round(F(a*u + b*v, 100) + e), round(F(c*u + d*v, 100) + f)
    if kind == "nonlinear" and u > 45:
        x, y = x + (u-45)//2, y - (u-45)//3
    return [x, y]


def observation(p, name, kind, phase, i, u, v):
    if kind == "collinear" and phase == "fit":
        v = 0
    x, y = truth(p, u, v, kind)
    r = rng("measurement", name, phase, i, u, v)
    x += r.randint(-1, 1)
    y += r.randint(-1, 1)
    aux = r.randint(12, 38)
    if kind == "missing" and phase == "fit":
        y = None
    if kind == "disputed" and phase == "witness":
        x += 20
    return [u, v, x, y, aux]


def dot(a, b):
    return sum(x*y for x, y in zip(a, b))


def det(m):
    a, b, c = m
    return (a[0]*(b[1]*c[2]-b[2]*c[1])
            - a[1]*(b[0]*c[2]-b[2]*c[0])
            + a[2]*(b[0]*c[1]-b[1]*c[0]))


def source_model():
    points = [(-90,-80), (-90,80), (90,-80), (90,80),
              (0,0), (70,0), (0,-70), (30,55)]
    rows = [observation(machine(f"source.{i}"), f"source.{i}", "regular", "source", j, u, v)
            for i in range(4) for j, (u, v) in enumerate(points)]
    z = [(r[0], r[1], 1) for r in rows]
    m = [[sum(v[i]*v[j] for v in z) for j in range(3)] for i in range(3)]
    denominator = det(m)
    require(denominator != 0, "singular source")
    result = []
    for axis in (2, 3):
        rhs = [sum(v[i]*r[axis] for v, r in zip(z, rows)) for i in range(3)]
        result.append([F(det([[rhs[i] if j == k else m[i][j] for j in range(3)]
                              for i in range(3)]), denominator) for k in range(3)])
    return result


def inverse(model, x, y):
    (a, b, e), (c, d, f) = model
    den = a*d - b*c
    if not den:
        return None
    u = round((d*(x-e)-b*(y-f))/den)
    v = round((a*(y-f)-c*(x-e))/den)
    return [u, v] if max(abs(u), abs(v)) <= 100 else None


def gate(model, rows):
    if model is None or not rows or any(r[2] is None or r[3] is None for r in rows):
        return "unknown"
    return "accept" if all(abs(dot(axis, (r[0], r[1], 1))-r[j+2]) <= 4
                           for r in rows for j, axis in enumerate(model)) else "reject"


def run(directory):
    require((directory / "candidate-sha256.txt").read_text().strip() == SHA, "candidate digest")
    source = source_model()
    summary = {}
    lines = (directory / "episodes.jsonl").read_text().splitlines()
    require(len(lines) == len(KINDS), "episode count")
    for i, line in enumerate(lines):
        e = json.loads(line)
        name, kind = f"new.{i}", KINDS[i]
        require((e["robot"], e["kind"]) == (name, kind), f"{name} identity")
        p = machine(name)
        fit = [observation(p, name, kind, "fit", j, *q) for j, q in enumerate(PROBES)]
        require(e["fit"] == fit, f"{name} fit measurements")
        params = e["params"]
        if params is not None:
            require(set(params) == {"xu","xv","x0","yu","yv","y0","bad"}
                    and all(type(v) is int and -(2**31) <= v < 2**31 for v in params.values()),
                    f"{name} params")
        wp = WITNESSES if params is not None else []
        witness = [observation(p, name, kind, "witness", j, *q) for j, q in enumerate(wp)]
        require(e["witness"] == witness, f"{name} witness measurements")
        overlap = sorted(set(PROBES).intersection(wp))
        actual = sorted(set(tuple(r[:2]) for r in fit).intersection(tuple(r[:2]) for r in witness))
        require(e["probe_witness_overlap"] == list(map(list, overlap))
                and e["actual_overlap"] == list(map(list, actual)), f"{name} overlap")
        def predict(u, v):
            return [round(F(params[k+"u"]*u + params[k+"v"]*v + params[k+"0"], 10000))
                    for k in ("x", "y")]
        preds = [predict(*q) for q in wp]
        require(e["predictions"] == preds, f"{name} predictions")
        independent = ("unknown" if not witness else "reject" if any(
            max(abs(a-b) for a, b in zip(q, r[2:4])) > 4
            for q, r in zip(preds, witness)) else "accept")
        require(e["independent_witness"] == independent, f"{name} independent witness")
        verdict = e["author_verdict"]
        require(verdict in ("accept", "reject", "unknown"), f"{name} author verdict")
        if params is None:
            require(verdict == "unknown", f"{name} absent params")
        if params is not None:
            residual_bad = any(abs(predict(*r[:2])[j] - r[j+2]) > 4
                               for r in fit for j in range(2) if r[j+2] is not None)
            require(params["bad"] == int(residual_bad), f"{name} fit residual flag")
            witness_bad = any(abs(predict(*r[:2])[j] - r[j+2]) > 4
                              for r in witness for j in range(2) if r[j+2] is not None)
            complete = sum(r[2] is not None and r[3] is not None for r in witness)
            expected_verdict = ("reject" if residual_bad or witness_bad else
                                "unknown" if complete < 2 else "accept")
            require(verdict == expected_verdict, f"{name} author verdict replay")
        effective = ("reject" if "reject" in (verdict, independent) else
                     "unknown" if "unknown" in (verdict, independent) else "accept")
        valid = [r for r in fit if r[2] is not None and r[3] is not None]
        bias = None if not valid else [(F(1), F(0), F(sum(r[2]-r[0] for r in valid), len(valid))),
                                       (F(0), F(1), F(sum(r[3]-r[1] for r in valid), len(valid)))]
        gates = dict(candidate=effective, direct="accept", bias=gate(bias, witness),
                     source=gate(source, witness))
        require(e["gates"] == gates, f"{name} gates")
        r = rng("targets", name)
        targets = [[r.randint(-55,55), r.randint(-55,55)] for _ in range(12)]
        diagnostics = {}
        for method, model in (("bias", bias), ("source", source)):
            count = 0
            for x, y in targets:
                cmd = inverse(model, x, y) if model is not None else None
                if cmd is not None:
                    count += max(abs(a-b) for a,b in zip(truth(p, *cmd, kind), (x,y))) <= 4
            diagnostics[method] = dict(targets=12, success_without_gate=count)
        require(e["diagnostics_without_gate"] == diagnostics, f"{name} diagnostics")
        results = e["results"]
        require(set(results) == set(METHODS), f"{name} methods")
        outcomes = {}
        for method in METHODS:
            entries = results[method]
            require(len(entries) == 12, f"{name} target count")
            outcomes[method] = []
            for target, entry in zip(targets, entries):
                require(entry["target"] == target, f"{name} target")
                cmd = entry["command"]
                if gates[method] != "accept":
                    require(cmd is None, f"{name} gated command")
                elif method == "candidate":
                    # All accepted targets in this frozen run have a command.
                    require(cmd is not None, f"{name} missing candidate command")
                elif method == "direct":
                    require(cmd == target, f"{name} direct command")
                elif method in ("bias", "source"):
                    require(cmd == inverse(bias if method == "bias" else source, *target),
                            f"{name} baseline command")
                if cmd is None:
                    pos, error, outcome = None, None, "no_command"
                else:
                    require(isinstance(cmd, list) and len(cmd) == 2 and
                            all(type(v) is int and abs(v) <= 100 for v in cmd), f"{name} command")
                    if method == "candidate":
                        require(params is not None and not params["bad"]
                                and max(abs(a-b) for a,b in zip(predict(*cmd), target)) <= 4,
                                f"{name} candidate predicted command")
                    pos = truth(p, *cmd, kind)
                    error = max(abs(a-b) for a,b in zip(pos, target))
                    outcome = "success" if error <= 4 else "false_accept"
                require((entry["position"], entry["error"], entry["outcome"]) ==
                        (pos, error, outcome), f"{name} {method} truth")
                outcomes[method].append(outcome)
        for method in METHODS:
            c = summary.setdefault(kind, {}).setdefault(method, dict.fromkeys(
                ("machines","targets","fit_ok","accept","reject","unknown","success",
                 "false_accept","machines_false_accept","fit_reads","witness_reads",
                 "regressions","improvements"), 0))
            c["machines"] += 1
            c["targets"] += 12
            c["fit_ok"] += int(params is not None if method == "candidate" else
                               bias is not None if method == "bias" else method == "source")
            c[gates[method]] += 1
            o = outcomes[method]
            c["success"] += o.count("success")
            c["false_accept"] += o.count("false_accept")
            c["machines_false_accept"] += int("false_accept" in o)
            c["fit_reads"] += len(fit) if method in ("candidate", "bias") else 0
            c["witness_reads"] += len(witness) if method != "direct" else 0
            if method != "candidate":
                cand = outcomes["candidate"]
                c["regressions"] += sum(a == "success" and b != "success" for a,b in zip(o,cand))
                c["improvements"] += sum(a != "success" and b == "success" for a,b in zip(o,cand))
            if method in diagnostics:
                c.setdefault("diagnostic_targets", 0)
                c.setdefault("diagnostic_success_without_gate", 0)
                c["diagnostic_targets"] += 12
                c["diagnostic_success_without_gate"] += diagnostics[method]["success_without_gate"]
    require(summary == json.loads((directory / "summary.json").read_text()), "summary mismatch")
    return summary


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: audit.py RESULT_DIRECTORY")
    try:
        print(json.dumps(run(Path(sys.argv[1])), ensure_ascii=False, indent=2))
    except (ValueError, KeyError, TypeError, IndexError, OSError) as exc:
        sys.exit(f"audit failed: {exc}")
