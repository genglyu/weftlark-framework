"""Time an edit to the offline two-skill example. No compiler installation or device access."""

import argparse
import csv
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORE = ("cpp/src/types.cpp", "cpp/src/runtime.cpp")
EXAMPLE = "examples/cpp/skills.cpp"
BROKEN = "missing_policy_value"


def replace_once(text, before, after):
    if text.count(before) != 1:
        raise ValueError(f"Expected one {before!r} in {EXAMPLE}. Check the fixture.")
    return text.replace(before, after)


def instrument():
    # Observe the fake device itself. A compiler reusing the old binary must fail the test.
    return replace_once(
        (ROOT / EXAMPLE).read_text(),
        "bool try_write(const Write&) noexcept override {",
        "bool try_write(const Write& command) noexcept override {\n"
        '        std::printf("write %d\\n", int(command.values[0]));',
    )


def invoke(args, directory, env, *, error=False):
    proc = subprocess.run(
        args, cwd=directory, env=env, capture_output=True, text=True, timeout=120
    )
    if (error and proc.returncode != 1) or (not error and proc.returncode != 0):
        raise RuntimeError(f"{args} returned {proc.returncode}\n{proc.stdout}\n{proc.stderr}")
    return proc


def repair(code, reports):
    """Use the reported byte position only for the one error injected by this fixture."""
    lines = code.encode().splitlines(keepends=True)
    for msg in reports:
        if msg["severity"] != "error" or msg["file"] != EXAMPLE or BROKEN not in msg["message"]:
            continue
        row, col = msg["line"] - 1, msg["col"] - 1
        if 0 <= row < len(lines) and col >= 0 and lines[row].startswith(BROKEN.encode(), col):
            line = lines[row]
            lines[row] = line[:col] + b"12" + line[col + len(BROKEN) :]
            return b"".join(lines).decode()
    raise ValueError(f"FTLC did not locate the injected token: {reports}")


def trial(compiler, whole, root, source, standard):
    env = dict(os.environ)
    for key in ("FTLC_CACHE_DIR", "XDG_CACHE_HOME", "TMPDIR", "HOME"):
        (root / key).mkdir()
        env[key] = str(root / key)
    (root / EXAMPLE).parent.mkdir(parents=True)
    (root / CORE[0]).parent.mkdir(parents=True)
    for path in CORE:
        shutil.copyfile(ROOT / path, root / path)
    shutil.copytree(ROOT / "cpp/include", root / "include")
    exe = root / "demo"
    flags = ["--diagnostics-format=json"] if whole else [f"-std=c++{standard}"]
    compile_cmd = [compiler, "-O0", "-Iinclude", *flags]
    files = (*CORE, EXAMPLE)

    def compile_object(path, *, error=False):
        return invoke([*compile_cmd, "-c", path, "-o", path + ".o"], root, env, error=error)

    def build(first, error):
        if whole:
            return invoke([*compile_cmd, *files, "-o", exe], root, env, error=error)
        if first:
            with ThreadPoolExecutor(max_workers=len(files)) as workers:
                list(workers.map(compile_object, files))
        else:
            result = compile_object(EXAMPLE, error=error)
            if error:
                return result
        return invoke([compiler, *(p + ".o" for p in files), "-o", exe], root, env)

    timings = {}
    stages = [("initial", "10"), ("edit", "11"), ("diagnostic", BROKEN)]
    if whole:
        stages.append(("repair", "12"))
    for stage, value in stages:
        if stage != "repair":
            code = replace_once(source, "Values{10}", "Values{" + value + "}")
        (root / EXAMPLE).write_text(code)
        invalid = stage == "diagnostic"
        start = time.perf_counter_ns()
        proc = build(stage == "initial", invalid)
        if not invalid:
            proc = invoke([exe], root, env)
        # The fourth stage is a correctness check outside the three timed intervals.
        if stage != "repair":
            timings[stage] = round((time.perf_counter_ns() - start) / 1e6, 3)
        if invalid:
            if BROKEN not in proc.stderr:
                raise ValueError(proc.stderr)
            if whole:
                reports = [json.loads(line) for line in proc.stderr.splitlines()]
                code = repair(code, reports)
        else:
            expected = [
                f"write {value}",
                "write 30",
                "advisor selected hand",
                "write 70",
                "advisor selected base",
                "write 20",
                "write 0",
                "write 75",
                "base closed success",
                "hand closed unknown",
            ]
            if proc.stdout.splitlines() != expected:
                raise ValueError(f"{stage}: {proc.stdout!r}")
    return timings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ftlc", required=True, type=Path, help="FTLC executable")
    parser.add_argument(
        "--cxx",
        action="append",
        type=Path,
        default=[],
        help="GCC or Clang C++ driver. Repeat to compare several.",
    )
    parser.add_argument(
        "--std",
        choices=("20", "23", "26"),
        default="20",
        help="GCC/Clang mode (20 reproduces the original comparison)",
    )
    parser.add_argument("--trials", type=int, default=1)
    args = parser.parse_args()
    if args.trials <= 0:
        parser.error("trials must be positive")
    compilers = [p.absolute() for p in [args.ftlc, *args.cxx]]
    if len({p.name for p in compilers}) != len(compilers):
        parser.error("use distinct compiler names")
    source = instrument()
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["trial", "compiler", "initial_ms", "edit_ms", "diagnostic_ms"])
    rows = {compiler: [] for compiler in compilers}
    for compiler in compilers:
        version = subprocess.check_output([compiler, "--version"], text=True, timeout=15)
        print(compiler.name, version.splitlines()[0], file=sys.stderr)
    for index in range(args.trials):
        pivot = index % len(compilers)
        for compiler in compilers[pivot:] + compilers[:pivot]:
            with tempfile.TemporaryDirectory(prefix="weftlark-iteration-") as folder:
                result = trial(
                    compiler, compiler == args.ftlc.absolute(), Path(folder), source, args.std
                )
            writer.writerow([index + 1, compiler.name, *result.values()])
            sys.stdout.flush()
            rows[compiler].append(result)
    for compiler, results in rows.items():
        print(
            compiler.name,
            {key: statistics.median(row[key] for row in results) for key in results[0]},
            file=sys.stderr,
        )


if __name__ == "__main__":
    main()
