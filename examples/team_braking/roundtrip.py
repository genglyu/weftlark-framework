"""One agent turn between two local tool calls, plus a warm in-process baseline."""
import argparse
import json
import statistics
import time
from pathlib import Path

from .policy import compile_policy


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("start", "finish"))
    parser.add_argument("directory", type=Path)
    parser.add_argument("payload", help="Input rows file at start, JSON array of replies at finish")
    args = parser.parse_args()
    received = time.monotonic_ns()
    state = args.directory / "start.json"
    if args.operation == "start":
        rows = json.loads(Path(args.payload).read_text())
        if len(rows) != 32 or any(len(r) != 3 for r in rows):
            parser.error("Expected the 32 input triples")
        args.directory.mkdir(parents=True)
        msg = json.dumps(rows, separators=(",", ":"))
        state.write_text(json.dumps({"rows": rows, "ns": time.monotonic_ns()}))
        print(msg)
        return
    before = json.loads(state.read_text())
    reply = json.loads(args.payload)
    if len(reply) != 32 or not all(type(u) is int for u in reply):
        parser.error("Expected 32 integers")
    bound = [(compile_policy(k, g), t) for k, g, t in before["rows"]]
    local = [fn(t) for fn, t in bound]
    samples = []
    for _ in range(1000):
        t0 = time.perf_counter_ns()
        actions = [fn(t) for fn, t in bound]
        samples.append(time.perf_counter_ns() - t0)
        if actions != local:
            raise ValueError("Local action changed")
    report = {"reply": reply, "elapsed_ns": received - before["ns"],
              "n": len(bound), "local_matches": sum(a == b for a, b in zip(reply, local)),
              "warm_batches": len(samples), "warm_local_median_ns": statistics.median(samples)}
    with (args.directory / "turn.json").open("x") as f:
        json.dump(report, f, indent=2)
        f.write("\n")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
