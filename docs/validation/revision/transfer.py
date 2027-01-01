"""Same-host, per-machine replay of the reviewed program, not a security sandbox."""
import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SHA = "71edbf056aac5501784910578f72fb26a897031dc3515a9bd53f172eb2d2c74a"
# Only the reviewed source is executed. The driver receives one record at a time.
DRIVER = """
import builtins, json, sys
allowed = 'abs all any bool dict enumerate float int len list max min range round sorted str sum tuple zip isinstance set reversed map filter next type divmod pow'
safe = {k: getattr(builtins, k) for k in allowed.split()}
ns = {'__builtins__': safe}
def read():
    return json.loads(sys.stdin.readline())
def reply(value):
    print(json.dumps(value, separators=(',', ':')), flush=True)
source, base = read()
exec(compile(source, '<reviewed>', 'exec'), ns)
rows = []
for _ in range(20):
    cmd = ns['next_probe'](base, rows)
    reply(cmd)
    rows.append(read())
reply(ns['next_probe'](base, rows))
p = ns['fit'](base, rows)
reply(p)
if p is None:
    sys.exit()
points = ns['witness'](p)
reply([points, [ns['predict'](p, *q) for q in points],
       [ns['predict'](p, *q) for q in [(55,-45),(-55,45)]]])
for line in sys.stdin:
    x,y = json.loads(line)
    cmd = ns['command'](p,x,y)
    reply([cmd, ns['predict'](p,*cmd) if cmd is not None else None])
"""


def require(ok, message):
    if not ok:
        raise ValueError(message)


def check_machine(row, source, targets):
    with tempfile.TemporaryDirectory() as cwd:
        proc = subprocess.Popen([sys.executable, "-IB", "-c", DRIVER], cwd=cwd,
                                env={"PATH": os.defpath}, stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

        def send(value):
            proc.stdin.write(json.dumps(value, separators=(",", ":")) + "\n")
            proc.stdin.flush()

        def receive():
            line = proc.stdout.readline()
            require(bool(line), "child ended before reply")
            return json.loads(line)

        try:
            send([source, row["base"]])
            require(len(row["extra_fit"]) == 20, "fit count")
            for reading in row["extra_fit"]:
                require(receive() == reading[:2], "probe")
                send(reading)
            require(receive() is None, "probe termination")
            params = receive()
            require(params == row["params"] and params is not None, "fit")
            points, predictions, old_predictions = receive()
            require(points == [r[:2] for r in row["new_witness"]]
                    and predictions == row["witness_predictions"]
                    and old_predictions == row["old_witness_predictions"], "witness")
            require(row["new_gate"] == "accept", "closed gate")
            for target, entry in zip(targets, row["targets"]):
                send(target)
                cmd, pred = receive()
                require(cmd == entry["new"]["proposed"] and pred == entry["new"]["predicted"],
                        "target proposal")
            proc.stdin.close()
            require(proc.wait(timeout=10) == 0, "child exit")
            return json.dumps(params, sort_keys=True, separators=(",", ":"))
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            proc.stdout.close()
            proc.stderr.close()


def main():
    if len(sys.argv) != 2:
        sys.exit("usage: transfer.py RESULT_DIRECTORY")
    source = (ROOT / "examples/transfer_lab/revised.py").read_bytes()
    require(hashlib.sha256(source).hexdigest() == SHA, "source digest")
    directory = Path(sys.argv[1])
    require((directory / "candidate-sha256.txt").read_text().strip() == SHA, "result digest")
    rows = [json.loads(line) for line in (directory / "episodes.jsonl").read_text().splitlines()]
    rows = [r for r in rows if r["group"] == "fresh.changed"]
    require(len(rows) == 36, "machine count")
    old = runpy.run_path(str(HERE.parent / "identification/audit.py"))
    vectors = set()
    for i, row in enumerate(rows):
        name = f"transfer.{i}"
        require(row["robot"] == name, "machine order")
        r = old["rng"]("targets", name)
        targets = [[r.randint(-55,55), r.randint(-55,55)] for _ in range(32)]
        require([e["target"] for e in row["targets"]] == targets, "target provenance")
        vectors.add(check_machine(row, source.decode(), targets))
    print(f"source_sha256 {SHA}")
    print(f"independent_processes {len(rows)}")
    print(f"distinct_parameter_vectors {len(vectors)}")
    print(f"matched {len(rows)} machines, {len(rows)*20} probes, {len(rows)*32} target proposals")
    print("same-host isolated-context replay; not a security sandbox or field takeover")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(f"transfer failed: {exc}")
