"""Private revision bench. Public export contains only anonymous failure observations."""
import argparse
import ast
from collections import Counter
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import random

OLD_SHA = "a6c06cafc4786bedc11dc51d9aec4cfa91917f5c16877c853054f67c07571724"
KEYS = ("xu", "xv", "x0", "yu", "yv", "y0")


def private_rng(*parts):
    digest = hashlib.sha256(repr(("revision-lab-2027-01", *parts)).encode()).digest()
    return random.Random(int.from_bytes(digest, "big"))


def affected(command):
    return command is not None and all(15 <= n <= 45 for n in command)


def predict(params, command):
    u, v = command
    return [round(Fraction(params[k + "u"] * u + params[k + "v"] * v + params[k + "0"], 10000))
            for k in ("x", "y")]


def load_old(path):
    """Load only the previously reviewed, byte-pinned author implementation."""
    from examples.transfer_lab.bench import load_author
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != OLD_SHA:
        raise ValueError("old author digest mismatch")
    return load_author(raw)


def regular_records(directory):
    rows = []
    with (directory / "episodes.jsonl").open(encoding="utf-8") as f:
        for line in f:
            row = json.loads(line)
            if row["kind"] == "regular":
                rows.append(row)
    if len(rows) != 36 or len({r["robot"] for r in rows}) != 36:
        raise ValueError("expected 36 unique regular records")
    return rows


def export_failures(directory):
    rows = regular_records(directory)
    names = sorted(r["robot"] for r in rows)
    aliases = [f"unit-{i:03d}" for i in range(len(names))]
    private_rng("aliases").shuffle(aliases)
    alias = dict(zip(names, aliases))
    failures = []
    for row in rows:
        old = {k: row["params"][k] for k in KEYS}
        for index, entry in enumerate(row["results"]["candidate"]):
            command = entry["command"]
            if command is None or not affected(command):
                continue
            position = [entry["position"][0] + 12, entry["position"][1]]
            target = entry["target"]
            if max(abs(a - b) for a, b in zip(position, target)) <= 4:
                raise ValueError("expected failed counterfactual")
            r = private_rng("noise", row["robot"], index)
            measured = [x + r.randint(-1, 1) for x in position]
            failures.append(dict(robot=alias[row["robot"]], old_params=old, target=target,
                                 command=command, predicted=predict(old, command),
                                 measured=measured, conclusion="failure"))
    if len(failures) != 22:
        raise ValueError("expected 22 failures")
    return failures


def aliases_for(rows):
    names = sorted(r["robot"] for r in rows)
    aliases = [f"unit-{i:03d}" for i in range(len(names))]
    private_rng("aliases").shuffle(aliases)
    return dict(zip(aliases, names))


def pair(value):
    if value is None:
        return None
    if (not isinstance(value, (tuple, list)) or len(value) != 2
            or any(type(v) is not int or abs(v) > 100 for v in value)):
        raise ValueError("invalid command")
    return tuple(value)


def physical(p, u, v, condition):
    from examples.transfer_lab.bench import physical as original
    x, y = original(p, u, v)
    if condition == "changed" and 15 <= u <= 45 and 15 <= v <= 45:
        x += 12
    if condition == "shifted" and 22 <= u <= 52 and 22 <= v <= 52:
        x += 12
    if condition == "negative" and 15 <= u <= 45 and 15 <= v <= 45:
        x -= 12
    return [x, y]


def measurement(name, command, condition, phase, occurrence):
    from examples.transfer_lab.bench import machine
    u, v = command
    x, y = physical(machine(name), u, v, condition)
    # A repeated command receives independent noise. Equal commands at the
    # same occurrence and phase share noise across methods and conditions.
    r = private_rng("measurement", name, phase, u, v, occurrence)
    return [u, v, x + r.randint(-1, 1), y + r.randint(-1, 1)]


def measurements(name, commands, condition, phase):
    occurrences = Counter()
    result = []
    for command in commands:
        u, v = pair(command)
        n = occurrences[u, v]
        occurrences[u, v] += 1
        result.append(measurement(name, (u, v), condition, phase, n))
    return result


def collect_public(data, queries, round_number):
    rows = regular_records(data)
    aliases = aliases_for(rows)
    if round_number not in (1, 2) or not isinstance(queries, list) or len(queries) > 32:
        raise ValueError("invalid round or query count")
    permitted = set()
    # Only aliases represented in the public failure set may query.
    for row in export_failures(data):
        permitted.add(row["robot"])
    counts = Counter()
    out = []
    for entry in queries:
        if not isinstance(entry, list) or len(entry) != 3:
            raise ValueError("expected [alias,u,v]")
        alias, u, v = entry
        if alias not in permitted:
            raise ValueError("unknown alias")
        command = pair([u, v])
        n = counts[alias, command]
        counts[alias, command] += 1
        _, _, x, y = measurement(aliases[alias], command, "changed", f"public.{round_number}", n)
        out.append([alias, u, v, x, y])
    return out


def clone(value):
    return json.loads(json.dumps(value, allow_nan=False))


def parameter_map(value):
    if value is None:
        return None
    if not isinstance(value, dict) or not all(type(k) is str and type(v) is int
            and -(2**31) <= v < 2**31 for k, v in value.items()):
        raise ValueError("parameters must be a flat string to i32 map")
    return clone(value)


def load_new(path, expected, old):
    if len(expected) != 64 or any(c not in "0123456789abcdef" for c in expected):
        raise ValueError("invalid reviewed SHA-256")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("new author digest mismatch")
    tree = ast.parse(raw.decode("utf-8"), filename="<reviewed revision>")
    forbidden = (ast.Global, ast.Nonlocal, ast.ClassDef, ast.AsyncFunctionDef, ast.With,
                 ast.AsyncWith, ast.Delete, ast.Try, ast.Raise)
    for node in ast.walk(tree):
        if isinstance(node, forbidden):
            raise ValueError("unsupported candidate syntax")
        if isinstance(node, ast.Name) and node.id.startswith("__"):
            raise ValueError("private name")
        if isinstance(node, ast.arg) and node.arg.startswith("__"):
            raise ValueError("private argument")
        if isinstance(node, ast.Attribute) and node.attr.startswith("_"):
            raise ValueError("private attribute")
        if isinstance(node, ast.Import) and any(a.name not in ("math", "fractions")
                or (a.asname or "").startswith("__") for a in node.names):
            raise ValueError("unsupported import")
        if isinstance(node, ast.ImportFrom) and (node.module not in ("math", "fractions")
                or node.level or any(a.name.startswith("_") or (a.asname or "").startswith("__")
                                     for a in node.names)):
            raise ValueError("unsupported import")
    import builtins
    allowed = ("abs", "all", "any", "bool", "dict", "enumerate", "float", "int", "len",
               "list", "max", "min", "range", "round", "sorted", "str", "sum", "tuple",
               "zip", "isinstance", "set", "reversed", "map", "filter", "next", "type",
               "divmod", "pow", "__import__")
    safe = {k: getattr(builtins, k) for k in allowed}
    safe["old_predict"] = lambda p, u, v: tuple(predict(p, (u, v)))
    safe["old_command"] = lambda p, x, y: old["command"](clone(p), x, y)
    ns = {"__builtins__": safe}
    exec(compile(tree, "<reviewed revision>", "exec"), ns)
    for key in ("next_probe", "fit", "predict", "command", "witness"):
        if not callable(ns.get(key)):
            raise ValueError("missing revision function " + key)
    return ns


def prediction(fn, params, command):
    if params is None or command is None:
        return None
    value = fn(clone(params), *command)
    if value is None:
        return None
    if not isinstance(value, (list, tuple)) or len(value) != 2 or any(type(x) is not int for x in value):
        raise ValueError("invalid predicted position")
    return list(value)


def witness_gate(predictions, rows):
    if len(predictions) != len(rows) or not rows or any(p is None for p in predictions):
        return "unknown"
    if any(max(abs(p[i] - r[i + 2]) for i in (0, 1)) > 4 for p, r in zip(predictions, rows)):
        return "reject"
    return "accept"


def evaluate(data, out, old_path, author_path, author_sha):
    from examples.transfer_lab import bench
    old = load_old(old_path)
    author = load_new(author_path, author_sha, old)
    regular = regular_records(data)
    sources = bench.sources()
    original_probes = [(0, 0), (90, 0), (-90, 0), (0, 90), (0, -90), (75, 75)]
    original_witness = [(55, -45), (-55, 45)]
    out.mkdir(parents=True, exist_ok=False)
    summary = {}
    with (out / "episodes.jsonl").open("x") as f:
        groups = [("original.clean", "clean"), ("original.changed", "changed"),
                  ("fresh.clean", "clean"), ("fresh.changed", "changed"),
                  ("fresh.shifted", "shifted"), ("fresh.negative", "negative")]
        for group, condition in groups:
            original = group.startswith("original")
            stats = {method: Counter() for method in ("old", "new")}
            paired = Counter()
            for i in range(36):
                name = f"new.{i}" if original else f"transfer.{i}"
                p = bench.machine(name)
                if original:
                    record = next(r for r in regular if r["robot"] == name)
                    base, base_fit, base_witness = record["params"], record["fit"], record["witness"]
                    old_gate = record["gates"]["candidate"]
                    targets = [r["target"] for r in record["results"]["candidate"]]
                else:
                    base_fit = [bench.observe(p, name, u, v, phase="fit", index=j)
                                for j, (u, v) in enumerate(original_probes)]
                    base = parameter_map(old["fit"](clone(base_fit), clone(sources)))
                    base_witness = [bench.observe(p, name, u, v, phase="witness", index=j)
                                    for j, (u, v) in enumerate(original_witness)]
                    if base is None:
                        old_gate = "unknown"
                    else:
                        v = old["validate"](clone(base), clone(base_witness))
                        g = witness_gate([predict(base, r[:2]) for r in base_witness], base_witness)
                        old_gate = "reject" if "reject" in (v, g) else "unknown" if "unknown" in (v, g) else "accept"
                    r = bench.rng("targets", name)
                    targets = [[r.randint(-55, 55), r.randint(-55, 55)] for _ in range(32)]
                extra = []
                counts = Counter()
                if base is not None:
                    for _ in range(20):
                        command = pair(author["next_probe"](clone(base), clone(extra)))
                        if command is None:
                            break
                        n = counts[command]
                        counts[command] += 1
                        extra.append(measurement(name, command, condition, "extra_fit", n))
                    params = parameter_map(author["fit"](clone(base), clone(extra)))
                else:
                    params = None
                wp = []
                if params is not None:
                    proposed_witness = author["witness"](clone(params))
                    if not isinstance(proposed_witness, (list, tuple)) or len(proposed_witness) != 2:
                        raise ValueError("expected two witness commands")
                    wp = [pair(q) for q in proposed_witness]
                    forbidden = set(original_probes + original_witness) | set(counts)
                    if None in wp or len(set(wp)) != 2 or any(q in forbidden for q in wp):
                        raise ValueError("witness must be distinct and unused")
                # Predictions are fixed before the new witness is measured.
                witness_predictions = [prediction(author["predict"], params, q) for q in wp]
                old_witness_predictions = [prediction(author["predict"], params, r[:2])
                                           for r in base_witness]
                new_witness = measurements(name, wp, condition, "extra_witness")
                checks = [witness_gate(witness_predictions, new_witness),
                          witness_gate(old_witness_predictions, base_witness)]
                new_gate = ("reject" if "reject" in checks else
                            "unknown" if params is None or "unknown" in checks else "accept")
                entries = []
                recovered_before = paired["recovered"]
                regressed_before = paired["regressed"]
                for x, y in targets:
                    outcome = {}
                    for method, model, gate in (("old", base, old_gate), ("new", params, new_gate)):
                        fn = old["command"] if method == "old" else author["command"]
                        pred_fn = (lambda p, u, v: predict(p, (u, v))) if method == "old" else author["predict"]
                        cmd = pair(fn(clone(model), x, y)) if gate == "accept" else None
                        pred = prediction(pred_fn, model, cmd)
                        reason = None
                        if gate != "accept":
                            reason = gate
                        elif cmd is None or pred is None:
                            reason = "unknown"
                        elif max(abs(pred[0] - x), abs(pred[1] - y)) > 4:
                            reason = "prediction_error"
                        sent = cmd if reason is None else None
                        pos = physical(p, *sent, condition) if sent is not None else None
                        error = max(abs(pos[0] - x), abs(pos[1] - y)) if pos is not None else None
                        state = ("success" if error <= 4 else "failure") if error is not None else (
                            "reject" if reason in ("reject", "prediction_error") else "unknown")
                        outcome[method] = dict(proposed=cmd, command=sent, predicted=pred,
                                               position=pos, error=error, outcome=state, reason=reason)
                    entries.append(dict(target=[x, y], **outcome))
                    paired["recovered"] += outcome["old"]["outcome"] != "success" and outcome["new"]["outcome"] == "success"
                    paired["regressed"] += outcome["old"]["outcome"] == "success" and outcome["new"]["outcome"] != "success"
                paired["recovered_machines"] += paired["recovered"] > recovered_before
                paired["regressed_machines"] += paired["regressed"] > regressed_before
                for method, gate in (("old", old_gate), ("new", new_gate)):
                    c = stats[method]
                    c["machines"] += 1
                    c["gate_" + gate] += 1
                    c["targets"] += len(entries)
                    for entry in entries:
                        c[entry[method]["outcome"]] += 1
                    for state in ("success", "failure", "reject", "unknown"):
                        c["machines_with_" + state] += any(
                            entry[method]["outcome"] == state for entry in entries)
                    c["extra_fit_reads"] += len(extra) if method == "new" else 0
                    c["extra_witness_reads"] += len(new_witness) if method == "new" else 0
                f.write(json.dumps(dict(group=group, robot=name, base=base, base_fit=base_fit,
                    base_witness=base_witness, extra_fit=extra, params=params,
                    new_witness=new_witness, witness_predictions=witness_predictions,
                    old_witness_predictions=old_witness_predictions, old_gate=old_gate,
                    new_gate=new_gate, targets=entries), separators=(",", ":")) + "\n")
            summary[group] = {**{k: dict(v) for k, v in stats.items()}, "paired": dict(paired)}
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    (out / "candidate-sha256.txt").write_text(author_sha + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--publish", action="store_true")
    mode.add_argument("--collect", action="store_true")
    mode.add_argument("--evaluate", action="store_true")
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--queries", type=Path)
    parser.add_argument("--round", type=int)
    parser.add_argument("--old", type=Path)
    parser.add_argument("--candidate", type=Path)
    parser.add_argument("--sha256")
    args = parser.parse_args()
    root = Path.cwd().resolve() / "build"
    out = args.out.resolve()
    if root not in out.parents:
        parser.error("--out must be under build")
    if args.publish or args.collect:
        if not out.is_dir() or any(out.iterdir()):
            parser.error("--out must be an empty directory")
        if args.publish:
            (out / "failures.json").write_text(json.dumps(export_failures(args.data), separators=(",", ":")) + "\n")
        else:
            if args.queries is None or args.round is None:
                parser.error("--collect requires --queries and --round")
            queries = json.loads(args.queries.read_text())
            result = collect_public(args.data, queries, args.round)
            (out / "responses.json").write_text(json.dumps(result, separators=(",", ":")) + "\n")
    else:
        if not all((args.old, args.candidate, args.sha256)):
            parser.error("--evaluate requires --old, --candidate and --sha256")
        evaluate(args.data, out, args.old, args.candidate, args.sha256)


if __name__ == "__main__":
    main()
