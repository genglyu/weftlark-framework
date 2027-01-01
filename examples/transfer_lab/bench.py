"""Offline synthetic transfer benchmark. Publish first, score only with an authorized candidate."""
import argparse
import ast
import csv
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import random

ROOT = Path.cwd().resolve() / "build"
SEED = 731947
SOURCE_COMMANDS = ((-90, -80), (-90, 80), (90, -80), (90, 80),
                   (0, 0), (70, 0), (0, -70), (30, 55))
KINDS = ("regular",) * 36 + ("nonlinear",) * 8 + ("collinear",) * 4 + ("missing",) * 4 + ("disputed",) * 4
LIMIT = 100
TOL = 4


def rng(*parts):
    key = repr((SEED, *parts)).encode()
    return random.Random(int.from_bytes(hashlib.sha256(key).digest(), "big"))


def machine(name):
    r = rng("machine", name)
    return (r.randint(82, 118), r.choice((-1, 1)) * r.randint(10, 27),
            r.choice((-1, 1)) * r.randint(10, 27), r.randint(82, 118),
            r.randint(-16, 16), r.randint(-16, 16))


def physical(p, u, v, kind="regular"):
    a, b, c, d, e, f = p
    x = round(Fraction(a * u + b * v, 100) + e)
    y = round(Fraction(c * u + d * v, 100) + f)
    if kind == "nonlinear" and u > 45:
        x += (u - 45) // 2
        y -= (u - 45) // 3
    return x, y


def observe(p, name, u, v, kind="regular", phase="source", index=0):
    x, y = physical(p, u, v, kind)
    r = rng("measurement", name, phase, index, u, v)
    x += r.randint(-1, 1)
    y += r.randint(-1, 1)
    aux = r.randint(12, 38)
    if kind == "missing" and phase == "fit":
        y = None
    if kind == "disputed" and phase == "witness":
        x += 20
    return [u, v, x, y, aux]


def sources():
    return [{"robot": f"source.{i}",
             "observations": [observe(machine(f"source.{i}"), f"source.{i}", u, v, index=j)
                              for j, (u, v) in enumerate(SOURCE_COMMANDS)]}
            for i in range(4)]


PUBLIC = """# 二维滑台适配任务

每次命令前滑台回零。命令 u、v 和测得位置 x、y 使用相同整数单位。
每台机器人可能需要不同的定位补偿。你只有下方四台来源机器的观测。
请设计一个可迁移的 Python 程序，自行决定本机探测、拟合、独立见证和目标求解方式。
新机器命令每轴须为 [-100,100] 整数，目标每轴为 [-55,55] 整数。
两轴位置误差均不超过 4 才成功。每台最多六次拟合探测，另最多两次独立见证。
见证不得用于拟合。独立见证以预测与读数每轴差不超过 4 为通过依据，
缺测或无法预测时保留未知。读数可能缺失，见证也可能反对拟合。
不允许依赖新机器的隐藏参数、评分数据或外部输入。

请只返回 Python 源码，实现以下纯函数
- probes(sources) 返回事先选定的命令对列表，最多六对。
- fit(readings, sources) 根据本机拟合读数返回一层参数字典或 None。
- witness(params) 返回一至两对独立见证命令。
- validate(params, readings) 返回字符串 accept、reject 或 unknown。
- predict(params, u, v) 返回预测位置整数对，或 None。
- command(params, x, y) 返回整数命令对，或 None。
sources 是下表对应的机器列表，每项含 robot 和 observations。
每条读数为 [u,v,x,y,aux]，缺失位置为 None，aux 是额外记录列。
探测返回实际命令及读数，实际命令可能与请求不同。见证读数只传给 validate。
params 为一层 dict，键为字符串，值为有符号 i32 整数。缩放比例由你定义，
请用源码注释说明。程序仅可导入 math、fractions，只用确定性计算。
允许的内建为 abs、all、any、bool、dict、enumerate、float、int、len、list、
max、min、range、round、sorted、str、sum、tuple、zip、isinstance、set、
reversed、map、filter、next、type、divmod、pow。可使用 _ 变量。
禁止私有属性、双下划线名称、类、异常处理、with、global、nonlocal、del、raise，
不访问文件、网络、时钟或随机源。
评估方会在看候选前固定目标、测量判据和预算。请同时说明何时拒绝或保留未知。

## 来源观测

每行依次为 robot,u,v,x,y,aux。

```csv
"""


def publish(out):
    out.mkdir(parents=True, exist_ok=False)
    data = sources()
    import io
    stream = io.StringIO()
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(("robot", "u", "v", "x", "y", "aux"))
    for robot in data:
        for row in robot["observations"]:
            writer.writerow([robot["robot"], *row])
    (out / "task.md").write_text(PUBLIC + stream.getvalue() + "```\n", encoding="utf-8")
    (out / "sources.json").write_text(json.dumps(data, separators=(",", ":")) + "\n")


def linear_fit(rows):
    """Reference least squares, used only by fixed baselines."""
    valid = [r for r in rows if len(r) == 5 and r[2] is not None and r[3] is not None]
    if len(valid) < 3:
        return None
    z = [(Fraction(u), Fraction(v), Fraction(1)) for u, v, *_ in valid]
    matrix = [[sum(w[i] * w[j] for w in z) for j in range(3)] +
              [sum(w[i] * row[axis] for w, row in zip(z, valid)) for axis in (2, 3)]
              for i in range(3)]
    for col in range(3):
        pivot = next((i for i in range(col, 3) if matrix[i][col]), None)
        if pivot is None:
            return None
        matrix[col], matrix[pivot] = matrix[pivot], matrix[col]
        scale = matrix[col][col]
        matrix[col] = [v / scale for v in matrix[col]]
        for i in range(3):
            if i != col:
                scale = matrix[i][col]
                matrix[i] = [a - scale * b for a, b in zip(matrix[i], matrix[col])]
    return ([matrix[i][3] for i in range(3)], [matrix[i][4] for i in range(3)])


def predict(p, u, v):
    return tuple(row[0] * u + row[1] * v + row[2] for row in p)


def inverse(p, x, y):
    (a, b, e), (c, d, f) = p
    det = a * d - b * c
    if not det:
        return None
    u = round((d * (x - e) - b * (y - f)) / det)
    v = round((a * (y - f) - c * (x - e)) / det)
    return (u, v) if max(abs(u), abs(v)) <= LIMIT else None


def bias_fit(rows):
    valid = [r for r in rows if r[2] is not None and r[3] is not None]
    if not valid:
        return None
    e = Fraction(sum(x - u for u, v, x, y, _ in valid), len(valid))
    f = Fraction(sum(y - v for u, v, x, y, _ in valid), len(valid))
    return ([Fraction(1), Fraction(0), e], [Fraction(0), Fraction(1), f])


def gate(p, rows):
    if p is None or not rows or any(r[2] is None or r[3] is None for r in rows):
        return "unknown"
    return "accept" if all(max(abs(a - b) for a, b in zip(predict(p, r[0], r[1]), r[2:4])) <= TOL
                           for r in rows) else "reject"


def load_author(raw):
    # This is a restricted interface for reviewed local code, not an OS sandbox.
    tree = ast.parse(raw.decode("utf-8"), filename="<candidate>")
    forbidden = (ast.Global, ast.Nonlocal, ast.ClassDef, ast.AsyncFunctionDef, ast.With,
                 ast.AsyncWith, ast.Delete, ast.Try, ast.Raise)
    for node in ast.walk(tree):
        if isinstance(node, forbidden):
            raise ValueError("unsupported candidate syntax")
        if isinstance(node, ast.Name) and node.id.startswith("__"):
            raise ValueError("private names forbidden")
        if isinstance(node, ast.arg) and node.arg.startswith("__"):
            raise ValueError("private arguments forbidden")
        if isinstance(node, ast.Attribute) and node.attr.startswith("_"):
            raise ValueError("private attributes forbidden")
        if isinstance(node, ast.Import) and any(a.name not in ("math", "fractions") or (a.asname or "").startswith("__") for a in node.names):
            raise ValueError("unsupported import")
        if isinstance(node, ast.ImportFrom) and (node.module not in ("math", "fractions") or node.level or any(a.name.startswith("_") or (a.asname or "").startswith("__") for a in node.names)):
            raise ValueError("unsupported import")
    safe = {k: v for k, v in vars(__import__("builtins")).items() if k in
            ("abs", "all", "any", "bool", "dict", "enumerate", "float", "int", "len", "list",
             "max", "min", "range", "round", "sorted", "str", "sum", "tuple", "zip",
             "isinstance", "set", "reversed", "map", "filter", "next", "type", "divmod", "pow", "__import__")}
    ns = {"__builtins__": safe}
    exec(compile(tree, "<candidate>", "exec"), ns)
    for name in ("probes", "fit", "witness", "validate", "predict", "command"):
        if not callable(ns.get(name)):
            raise ValueError("missing candidate function " + name)
    return ns


def commands(values, maximum):
    if not isinstance(values, (list, tuple)) or len(values) > maximum:
        raise ValueError("invalid probe count")
    out = []
    for pair in values:
        if (not isinstance(pair, (list, tuple)) or len(pair) != 2
                or any(type(x) is not int or abs(x) > LIMIT for x in pair)):
            raise ValueError("invalid probe")
        pair = tuple(pair)
        if pair in out:
            raise ValueError("duplicate command")
        out.append(pair)
    return out


def target_set(name):
    r = rng("targets", name)
    return [(r.randint(-55, 55), r.randint(-55, 55)) for _ in range(12)]


def collect(p, name, kind, pairs, phase):
    rows = []
    for i, (u, v) in enumerate(pairs):
        if kind == "collinear" and phase == "fit":
            v = 0
        rows.append(observe(p, name, u, v, kind, phase, i))
    return rows


def copy(value):
    return json.loads(json.dumps(value, allow_nan=False))


def evaluate(out, candidate, expected_sha256):
    # Read once and execute only those exact reviewed bytes.
    if len(expected_sha256) != 64 or any(c not in "0123456789abcdef" for c in expected_sha256):
        raise ValueError("expected SHA-256 must be 64 lowercase hex characters")
    raw = candidate.read_bytes()
    actual_sha256 = hashlib.sha256(raw).hexdigest()
    if actual_sha256 != expected_sha256:
        raise ValueError("candidate digest mismatch")
    author = load_author(raw)
    out.mkdir(parents=True, exist_ok=False)
    source = sources()
    source_model = linear_fit([r for s in source for r in s["observations"]])
    selected = commands(author["probes"](json.loads(json.dumps(source))), 6)
    summaries = {}
    with (out / "episodes.jsonl").open("x") as f:
        for index, kind in enumerate(KINDS):
            name = f"new.{index}"
            p = machine(name)
            fit_rows = collect(p, name, kind, selected, "fit")
            params = author["fit"](json.loads(json.dumps(fit_rows)), json.loads(json.dumps(source)))
            if params is not None:
                if not isinstance(params, dict) or not all(
                        type(k) is str and type(v) is int and -(2**31) <= v < 2**31
                        for k, v in params.items()):
                    raise ValueError("params must be a flat string to i32 map")
                params = json.loads(json.dumps(params, allow_nan=False))
            wp = commands(author["witness"](copy(params)), 2) if params is not None else []
            # Freeze witness predictions before reading any witness measurements.
            predictions = []
            for u, v in wp:
                prediction = author["predict"](copy(params), u, v)
                if prediction is not None and (not isinstance(prediction, (tuple, list))
                        or len(prediction) != 2 or any(type(t) is not int for t in prediction)):
                    raise ValueError("invalid prediction")
                predictions.append(copy(prediction))
            overlap = sorted(set(selected).intersection(wp))
            witness = collect(p, name, kind, wp, "witness")
            actual_overlap = sorted({tuple(r[:2]) for r in fit_rows}.intersection(
                tuple(r[:2]) for r in witness))
            verdict = author["validate"](copy(params), copy(witness)) if params is not None else "unknown"
            if verdict not in ("accept", "reject", "unknown"):
                raise ValueError("invalid validation status")
            if not witness or any(q is None for q in predictions) or any(
                    r[2] is None or r[3] is None for r in witness):
                independent = "unknown"
            elif any(max(abs(q[0] - r[2]), abs(q[1] - r[3])) > TOL
                     for q, r in zip(predictions, witness)):
                independent = "reject"
            else:
                independent = "accept"
            effective = ("reject" if "reject" in (verdict, independent) else
                         "unknown" if "unknown" in (verdict, independent) else "accept")
            bias = bias_fit(fit_rows)
            gates = {"candidate": effective, "direct": "accept", "bias": gate(bias, witness),
                     "source": gate(source_model, witness)}
            models = {"bias": bias, "source": source_model}
            targets = target_set(name)
            diagnostics = {}
            for method, model in models.items():
                successes = 0
                for x, y in targets:
                    cmd = inverse(model, x, y) if model is not None else None
                    if cmd is not None:
                        px, py = physical(p, *cmd, kind)
                        successes += max(abs(px - x), abs(py - y)) <= TOL
                diagnostics[method] = {"targets": len(targets), "success_without_gate": successes}
            results = {}
            for method, status in gates.items():
                counts = summaries.setdefault(kind, {}).setdefault(method, {})
                for key in ("machines", "targets", "fit_ok", "accept", "reject", "unknown",
                            "success", "false_accept", "machines_false_accept", "fit_reads", "witness_reads",
                            "regressions", "improvements"):
                    counts.setdefault(key, 0)
                outcomes = []
                for x, y in targets:
                    if status != "accept":
                        cmd = None
                    elif method == "candidate":
                        cmd = author["command"](copy(params), x, y)
                    elif method == "direct":
                        cmd = (x, y)
                    else:
                        cmd = inverse(models[method], x, y)
                    if cmd is not None:
                        cmd = commands([cmd], 1)[0]
                        pos = physical(p, *cmd, kind)
                        error = max(abs(pos[0] - x), abs(pos[1] - y))
                        outcome = "success" if error <= TOL else "false_accept"
                    else:
                        pos, error, outcome = None, None, "no_command"
                    outcomes.append(dict(target=[x, y], command=cmd, position=pos, error=error, outcome=outcome))
                results[method] = outcomes
            for method, diagnostic in diagnostics.items():
                counts = summaries[kind].setdefault(method, {})
                counts["diagnostic_targets"] = counts.get("diagnostic_targets", 0) + diagnostic["targets"]
                counts["diagnostic_success_without_gate"] = counts.get("diagnostic_success_without_gate", 0) + diagnostic["success_without_gate"]
            for method, outcomes in results.items():
                counts = summaries[kind][method]
                counts["machines"] += 1
                counts["targets"] += len(targets)
                counts["fit_ok"] += (params is not None if method == "candidate" else
                                     bias is not None if method == "bias" else method == "source" and source_model is not None)
                counts[{"accept": "accept", "reject": "reject", "unknown": "unknown"}[gates[method]]] += 1
                counts["success"] += sum(x["outcome"] == "success" for x in outcomes)
                bad = sum(x["outcome"] == "false_accept" for x in outcomes)
                counts["false_accept"] += bad
                counts["machines_false_accept"] += bool(bad)
                counts["fit_reads"] += len(fit_rows) if method in ("candidate", "bias") else 0
                counts["witness_reads"] += len(witness) if method != "direct" else 0
                if method != "candidate":
                    counts["regressions"] += sum(a["outcome"] == "success" and b["outcome"] != "success"
                                                for a, b in zip(outcomes, results["candidate"]))
                    counts["improvements"] += sum(a["outcome"] != "success" and b["outcome"] == "success"
                                                 for a, b in zip(outcomes, results["candidate"]))
            f.write(json.dumps(dict(robot=name, kind=kind, fit=fit_rows, witness=witness,
                                    params=params, probe_witness_overlap=overlap, actual_overlap=actual_overlap, author_verdict=verdict, independent_witness=independent,
                                    predictions=predictions, diagnostics_without_gate=diagnostics, gates=gates, results=results), separators=(",", ":")) + "\n")
    (out / "summary.json").write_text(json.dumps(summaries, indent=2) + "\n")
    (out / "candidate-sha256.txt").write_text(actual_sha256 + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--publish", action="store_true")
    mode.add_argument("--candidate", type=Path)
    parser.add_argument("--sha256", help="reviewed candidate SHA-256, lowercase hex")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    out = args.out.resolve()
    if ROOT not in out.parents or out.exists():
        parser.error("--out must be a new directory under weftlark/build")
    if args.publish:
        publish(out)
    else:
        if not args.sha256:
            parser.error("--candidate requires a reviewed --sha256")
        evaluate(out, args.candidate, args.sha256)


if __name__ == "__main__":
    main()
