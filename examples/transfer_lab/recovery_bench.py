"""Private recovery bench helpers. Export only the two anonymous stopped cases."""
import argparse
import ast
import hashlib
import json
import random
import runpy
from collections import Counter
from pathlib import Path

FROZEN_SHA = "925a8b1a4a0dc9896d7c9d57bb81f78b0c7cf11a2e3c277ef79e0f2b465cdbd9"


def frozen_records(path):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != FROZEN_SHA:
        raise ValueError("frozen episode digest mismatch")
    return [row for line in raw.splitlines()
            if (row := json.loads(line))["group"] == "fresh.shifted"]


def public_records(path):
    rows = frozen_records(path)
    if len(rows) != 36:
        raise ValueError("expected 36 stopped machines")
    selected = rows[:2]
    result = []
    for alias, row in zip(("A", "B"), selected):
        if row["params"] is not None or len(row["base_fit"]) != 6 or len(row["base_witness"]) != 2:
            raise ValueError("unexpected stopped record")
        if len(row["extra_fit"]) != 20:
            raise ValueError("expected 20 additional readings")
        result.append(dict(alias=alias, base=row["base"],
                           base_fit=[r[:4] for r in row["base_fit"]],
                           base_witness=[r[:4] for r in row["base_witness"]],
                           extra_fit=[r[:4] for r in row["extra_fit"]], fit=None))
    return result


def collect(path, queries, round_number):
    if round_number not in (1, 2) or not isinstance(queries, list) or len(queries) > 24:
        raise ValueError("invalid round or query count")
    rows = frozen_records(path)
    if len(rows) != 36:
        raise ValueError("expected 36 stopped records")
    names = dict(zip(("A", "B"), (r["robot"] for r in rows[:2])))
    bench = runpy.run_path(str(Path(__file__).resolve().with_name("bench.py")))
    occurrences = Counter()
    result = []
    for query in queries:
        if not isinstance(query, list) or len(query) != 3:
            raise ValueError("expected [alias,u,v]")
        alias, u, v = query
        if alias not in names or any(type(x) is not int or abs(x) > 100 for x in (u, v)):
            raise ValueError("invalid alias or command")
        name = names[alias]
        x, y = bench["physical"](bench["machine"](name), u, v)
        if 22 <= u <= 52 and 22 <= v <= 52:
            x += 12
        occurrence = occurrences[alias, u, v]
        occurrences[alias, u, v] += 1
        seed = hashlib.sha256(repr(("recovery-probe-v1", round_number, name, u, v,
                                    occurrence)).encode()).digest()
        rng = random.Random(int.from_bytes(seed, "big"))
        result.append([alias, u, v, x + rng.randint(-1, 1), y + rng.randint(-1, 1)])
    return result


def clone(value):
    return json.loads(json.dumps(value, allow_nan=False))


def command_pair(value):
    if value is None:
        return None
    if (not isinstance(value, (list, tuple)) or len(value) != 2
            or any(type(n) is not int or abs(n) > 100 for n in value)):
        raise ValueError("invalid command pair")
    return list(value)


def parameter_map(value):
    if value is None:
        return None
    if not isinstance(value, dict) or not all(
            type(k) is str and type(v) is int and -(2**31) <= v < 2**31
            for k, v in value.items()):
        raise ValueError("expected flat string to i32 parameters")
    return clone(value)


def load_recovery(path, expected_sha256):
    """Load only the exact locally reviewed author bytes."""
    if len(expected_sha256) != 64 or any(c not in "0123456789abcdef" for c in expected_sha256):
        raise ValueError("invalid reviewed digest")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise ValueError("recovery author digest mismatch")
    tree = ast.parse(raw.decode("utf-8"), filename="<reviewed recovery>")
    forbidden = (ast.Global, ast.Nonlocal, ast.ClassDef, ast.AsyncFunctionDef, ast.With,
                 ast.AsyncWith, ast.Delete, ast.Try, ast.Raise)
    for node in ast.walk(tree):
        if isinstance(node, forbidden):
            raise ValueError("unsupported author syntax")
        if isinstance(node, ast.Name) and node.id.startswith("__"):
            raise ValueError("private author name")
        if isinstance(node, ast.arg) and node.arg.startswith("__"):
            raise ValueError("private author argument")
        if isinstance(node, ast.Attribute) and node.attr.startswith("_"):
            raise ValueError("private author attribute")
        if isinstance(node, ast.Import) and any(
                a.name not in ("math", "fractions") or (a.asname or "").startswith("__")
                for a in node.names):
            raise ValueError("unsupported author import")
        if isinstance(node, ast.ImportFrom) and (
                node.module not in ("math", "fractions") or node.level
                or any(a.name.startswith("_") or (a.asname or "").startswith("__")
                       for a in node.names)):
            raise ValueError("unsupported author import")
    import builtins
    allowed = ("abs", "all", "any", "bool", "dict", "enumerate", "float", "int", "len",
               "list", "max", "min", "range", "round", "sorted", "str", "sum", "tuple",
               "zip", "isinstance", "set", "reversed", "map", "filter", "next", "type",
               "divmod", "pow", "__import__")
    namespace = {"__builtins__": {k: getattr(builtins, k) for k in allowed}}
    exec(compile(tree, "<reviewed recovery>", "exec"), namespace)
    for key in ("next_probe", "fit", "witness", "predict", "command", "local"):
        if not callable(namespace.get(key)):
            raise ValueError("missing recovery function " + key)
    return namespace


def advance(author, base, rows, limit, measure):
    """Extend a private copy to limit, or stop at the author's first None."""
    if not 0 <= len(rows) <= limit <= 20:
        raise ValueError("invalid probe limit")
    rows = clone(rows)
    while len(rows) < limit:
        cmd = command_pair(author["next_probe"](clone(base), clone(rows)))
        if cmd is None:
            return rows, True
        reading = measure(cmd, rows)
        if len(reading) != 4 or list(reading[:2]) != cmd:
            raise ValueError("invalid measurement")
        rows.append(list(reading))
    return rows, False


def local_proposal(author, base, rows, x, y):
    return command_pair(author["local"](clone(base), clone(rows), x, y))


def fit_revision(author, base, rows):
    return parameter_map(author["fit"](clone(base), clone(rows)))


def predict_revision(author, params, command):
    if params is None or command is None:
        return None
    value = author["predict"](clone(params), *command)
    if value is None:
        return None
    if not isinstance(value, (tuple, list)) or len(value) != 2 or any(type(x) is not int for x in value):
        raise ValueError("invalid prediction")
    return list(value)


def witness_check(predictions, readings):
    if not readings or len(predictions) != len(readings) or any(p is None for p in predictions):
        return "unknown"
    return ("reject" if any(max(abs(p[j] - r[j + 2]) for j in (0, 1)) > 4
                           for p, r in zip(predictions, readings)) else "accept")


def combined_gate(*checks):
    return "reject" if "reject" in checks else "unknown" if "unknown" in checks else "accept"


def test_measure(name, command, group, phase, occurrence):
    from examples.transfer_lab.bench import machine, physical
    u, v = command
    x, y = physical(machine(name), u, v)
    if group == "new.shifted" and 22 <= u <= 52 and 22 <= v <= 52:
        x += 12
    elif group == "new.varied":
        i = int(name.rsplit(".", 1)[1])
        if 8 + i % 14 <= u <= 38 + (7 * i) % 22 and 9 + (5 * i) % 15 <= v <= 40 + (11 * i) % 20:
            x += 12 if i % 2 == 0 else -12
    elif group == "new.remote" and -45 <= u <= -15 and 18 <= v <= 48:
        x += 12
    seed = hashlib.sha256(repr(("recovery-test-v1", name, phase, u, v, occurrence)).encode()).digest()
    rng = random.Random(int.from_bytes(seed, "big"))
    return [u, v, x + rng.randint(-1, 1), y + rng.randint(-1, 1)]


def sample_many(commands, measure):
    counts = Counter()
    rows = []
    for cmd in commands:
        key = tuple(cmd)
        n = counts[key]
        counts[key] += 1
        rows.append(measure(cmd, n))
    return rows


def probe_measure(name, group, replay, phase, prior=()):
    """Return a sampler whose occurrence counts include the shared base probes."""
    counts = Counter(tuple(r[:2]) for r in prior)
    def take(cmd, unused_rows):
        key = tuple(cmd)
        n = counts[key]
        counts[key] += 1
        if replay:
            from examples.transfer_lab.revision_bench import measurement
            return measurement(name, cmd, group.split(".")[1],
                               "extra_fit" if phase == "probe" else "extra_witness", n)
        return test_measure(name, cmd, group, phase, n)
    return take


def decide(author, params, gate, target, truth):
    cmd = command_pair(author["command"](clone(params), *target)) if gate == "accept" else None
    pred = predict_revision(author, params, cmd)
    reason = None
    if gate != "accept":
        reason = gate
    elif cmd is None or pred is None:
        reason = "unknown"
    elif max(abs(a - b) for a, b in zip(pred, target)) > 4:
        reason = "prediction_error"
    sent = cmd if reason is None else None
    pos = truth(sent) if sent is not None else None
    error = max(abs(a - b) for a, b in zip(pos, target)) if pos is not None else None
    outcome = (("success" if error <= 4 else "failure") if error is not None else
               "reject" if reason in ("reject", "prediction_error") else "unknown")
    return dict(proposed=cmd, command=sent, predicted=pred, position=pos, error=error,
                outcome=outcome, reason=reason)


def local_all(author, base, rows, targets):
    return [local_proposal(author, base, rows, *target) for target in targets]


def test_position(name, command, group):
    from examples.transfer_lab.bench import machine, physical
    u, v = command
    x, y = physical(machine(name), u, v)
    if group.endswith(".shifted") and 22 <= u <= 52 and 22 <= v <= 52:
        x += 12
    elif group == "new.varied":
        i = int(name.rsplit(".", 1)[1])
        if 8 + i % 14 <= u <= 38 + (7 * i) % 22 and 9 + (5 * i) % 15 <= v <= 40 + (11 * i) % 20:
            x += 12 if i % 2 == 0 else -12
    elif group == "new.remote" and -45 <= u <= -15 and 18 <= v <= 48:
        x += 12
    return [x, y]


def prior_gate_for(old, base, witness):
    if base is None:
        return "unknown"
    verdict = old["validate"](clone(base), clone(witness))
    preds = [predict_revision(old, base, r[:2]) for r in witness]
    return combined_gate(verdict, witness_check(preds, witness))


def prior_revision(prior, base, take_probe, take_witness, old_witness):
    """Replay V2's original acquisition and acceptance without giving it targets."""
    from examples.transfer_lab.revision_bench import parameter_map as old_map
    rows, _ = advance(prior, base, [], 20, take_probe)
    params = old_map(prior["fit"](clone(base), clone(rows))) if base is not None else None
    wp = []
    if params is not None:
        wp = [command_pair(q) for q in prior["witness"](clone(params))]
        if len(wp) != 2 or None in wp or len({tuple(q) for q in wp}) != 2:
            raise ValueError("invalid V2 witness")
    predictions = [predict_revision(prior, params, q) for q in wp]
    old_predictions = [predict_revision(prior, params, r[:2]) for r in old_witness]
    witness = sample_many(wp, lambda cmd, n: take_witness(cmd, n))
    gate = combined_gate(witness_check(predictions, witness), witness_check(old_predictions, old_witness))
    return dict(rows=rows, params=params, witness=witness, wp=predictions, op=old_predictions, gate=gate)


def evaluate_recovery(episodes, out, old_path, prior_path, author_path, author_sha):
    from examples.transfer_lab import bench, revision_bench as revision
    old = revision.load_old(old_path)
    prior_author = revision.load_new(prior_path, "71edbf056aac5501784910578f72fb26a897031dc3515a9bd53f172eb2d2c74a", old)
    author = load_recovery(author_path, author_sha)
    frozen = frozen_records(episodes)
    replay = {}
    for line in episodes.read_text().splitlines():
        row = json.loads(line)
        if row["group"] in ("fresh.shifted", "fresh.clean"):
            replay[row["group"], row["robot"]] = row
    if len(replay) != 72:
        raise ValueError("expected 72 replay records")
    out.mkdir(parents=True, exist_ok=False)
    groups = ("replay.shifted", "replay.clean", "new.clean", "new.shifted", "new.varied", "new.remote")
    summary = {}
    base_probes = [(0, 0), (90, 0), (-90, 0), (0, 90), (0, -90), (75, 75)]
    base_points = [(55, -45), (-55, 45)]
    with (out / "episodes.jsonl").open("x") as f:
        for group in groups:
            is_replay = group.startswith("replay.")
            stats = {key: Counter() for key in ("v1", "v2", "v3", "paired")}
            for i in range(36 if is_replay else 24):
                name = f"transfer.{i}" if is_replay else f"recovery.{i}"
                if is_replay:
                    original = replay["fresh." + group.split(".")[1], name]
                    base = original["base"]
                    base_fit = [r[:4] for r in original["base_fit"]]
                    base_witness = [r[:4] for r in original["base_witness"]]
                    prior = original["extra_fit"]
                    prior_gate = original["new_gate"]
                    prior_info = dict(params=original["params"], witness=original["new_witness"],
                                      wp=original["witness_predictions"],
                                      op=original["old_witness_predictions"])
                    old_gate = original["old_gate"]
                    targets = [t["target"] for t in original["targets"]]
                else:
                    base_fit = sample_many(base_probes, lambda q, n: test_measure(name, q, group, "probe", n))
                    base = revision.parameter_map(old["fit"](clone(base_fit), clone(bench.sources())))
                    base_witness = sample_many(base_points, lambda q, n: test_measure(name, q, group, "witness", n))
                    old_gate = prior_gate_for(old, base, base_witness)
                    probe = probe_measure(name, group, False, "probe", base_fit)
                    witness = probe_measure(name, group, False, "witness", base_witness)
                    prior_info = prior_revision(prior_author, base, probe, witness, base_witness)
                    prior, prior_gate = prior_info["rows"], prior_info["gate"]
                    rng = bench.rng("targets", name)
                    targets = [[rng.randint(-55, 55), rng.randint(-55, 55)] for _ in range(32)]

                # First freeze the eight-probe prefix and its local proposals.
                take = probe_measure(name, group, is_replay, "probe", () if is_replay else base_fit)
                if base is None:
                    cut, stopped = [], True
                else:
                    cut, stopped = advance(author, base, [], 8, take)
                cut_local = local_all(author, base, cut, targets) if base is not None else [None] * len(targets)
                stop_local = local_all(author, base, prior, targets) if base is not None else [None] * len(targets)
                if stopped or base is None:
                    rows = cut
                else:
                    rows, _ = advance(author, base, cut, 20, take)
                spent_local = local_all(author, base, rows, targets) if base is not None else [None] * len(targets)
                params = fit_revision(author, base, rows) if base is not None else None
                points = []
                if params is not None:
                    proposed = author["witness"](clone(params))
                    if not isinstance(proposed, (list, tuple)) or len(proposed) != 2:
                        raise ValueError("expected two recovery witnesses")
                    points = [command_pair(q) for q in proposed]
                    forbidden = {tuple(r[:2]) for r in base_fit + base_witness + rows}
                    if None in points or len({tuple(q) for q in points}) != 2 or any(tuple(q) in forbidden for q in points):
                        raise ValueError("recovery witness must be distinct and unused")
                wp = [predict_revision(author, params, q) for q in points]
                op = [predict_revision(author, params, r[:2]) for r in base_witness]
                take_witness = probe_measure(name, group, is_replay, "witness", () if is_replay else base_witness)
                witness = sample_many(points, lambda q, n: take_witness(q, []))
                gate = combined_gate(witness_check(wp, witness), witness_check(op, base_witness))
                truth = lambda cmd: test_position(name, cmd, group)
                entries = []
                for j, target in enumerate(targets):
                    if is_replay:
                        v1 = original["targets"][j]["old"]
                        v2 = original["targets"][j]["new"]
                    else:
                        v1 = decide(old, base, old_gate, target, truth)
                        v2 = decide(prior_author, prior_info["params"], prior_gate, target, truth)
                    v3 = decide(author, params, gate, target, truth)
                    entries.append(dict(target=target, v1=v1, v2=v2, v3=v3,
                                        local=dict(stop=stop_local[j], cut=cut_local[j], spent=spent_local[j])))
                f.write(json.dumps(dict(group=group, robot=name, base=base, base_fit=base_fit,
                    base_witness=base_witness, prior=prior, rows=rows, params=params, witness=witness,
                    wp=wp, op=op, gate=gate, prior_gate=prior_gate, old_gate=old_gate,
                    prior_params=prior_info["params"], prior_witness=prior_info["witness"],
                    prior_wp=prior_info["wp"], prior_op=prior_info["op"], targets=entries),
                    separators=(",", ":")) + "\n")
                for method in ("v1", "v2", "v3"):
                    c = stats[method]
                    c["machines"] += 1
                    c["targets"] += len(entries)
                    for state in ("success", "failure", "reject", "unknown"):
                        n = sum(t[method]["outcome"] == state for t in entries)
                        c[state] += n
                        c["machines_with_" + state] += bool(n)
                    c["issued"] += sum(t[method]["command"] is not None for t in entries)
                stats["v2"]["extra_probe_reads"] += len(prior)
                stats["v2"]["extra_witness_reads"] += len(prior_info["witness"])
                stats["v3"]["extra_probe_reads"] += len(rows)
                stats["v3"]["extra_witness_reads"] += len(witness)
                for method in ("v1", "v2"):
                    for entry in entries:
                        stats["paired"][method + "_recovered"] += (
                            entry[method]["outcome"] != "success" and entry["v3"]["outcome"] == "success")
                        stats["paired"][method + "_regressed"] += (
                            entry[method]["outcome"] == "success" and entry["v3"]["outcome"] != "success")
            summary[group] = {k: dict(v) for k, v in stats.items()}
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    (out / "candidate-sha256.txt").write_text(author_sha + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--publish", action="store_true")
    mode.add_argument("--collect", action="store_true")
    mode.add_argument("--evaluate", action="store_true")
    parser.add_argument("--queries", type=Path)
    parser.add_argument("--round", type=int)
    parser.add_argument("--old", type=Path)
    parser.add_argument("--prior", type=Path)
    parser.add_argument("--candidate", type=Path)
    parser.add_argument("--sha256")
    parser.add_argument("--episodes", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True, help="empty directory under build")
    args = parser.parse_args()
    root = Path.cwd().resolve() / "build"
    out = args.out.resolve()
    if root not in out.parents:
        parser.error("--out must be under build")
    if args.evaluate:
        if out.exists() or not all((args.old, args.prior, args.candidate, args.sha256)):
            parser.error("--evaluate requires a new output path and reviewed author paths and digest")
        evaluate_recovery(args.episodes, out, args.old, args.prior, args.candidate, args.sha256)
        return
    if not out.is_dir() or any(out.iterdir()):
        parser.error("--out must be an empty directory")
    if args.publish:
        filename, result = "records.json", public_records(args.episodes)
    else:
        if args.queries is None or args.round is None:
            parser.error("--collect requires --queries and --round")
        filename = "responses.json"
        result = collect(args.episodes, json.loads(args.queries.read_text()), args.round)
    (out / filename).write_text(json.dumps(result, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    main()
