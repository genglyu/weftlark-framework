"""Probe beyond the fixed suite with reproducible, mutated inputs to two independent peers."""

import json
import random
import subprocess
import sys
from collections import Counter
from pathlib import Path

from examples.python_peer import Peer
from weftlark.lock import canonical, parse

ROOT = Path(__file__).resolve().parents[2]
FRAMES = json.loads((ROOT / "protocol/base/suite.json").read_text())["frames"]
SEED = 20261229


def encode(obj):
    return json.dumps(obj, separators=(",", ":"), allow_nan=False)


def events(seed):
    rng = random.Random(seed)
    yield encode(FRAMES["config"])
    now = 0
    epoch = 3
    for generation in range(7, 47):
        task = f"T{generation}"
        start = now

        def event(name, offset, *, start=start, gen=generation, name_id=task, **patch):
            f = FRAMES[name].copy()
            f["at_ns"] = str(start + offset)
            if "generation" in f:
                f.update(generation=gen, task=name_id)
            if "sampled_ns" in f:
                f["sampled_ns"] = f["at_ns"]
            return f | patch

        def probes(f, gen=generation):
            # Always follow the perturbation with the actual event. Compare state changes too.
            if rng.randrange(2):
                key = rng.choice(sorted(f))
                bad = f.copy()
                mode = rng.randrange(4)
                if mode == 0:
                    bad.pop(key)
                elif mode == 1:
                    bad.update(generation=gen - 1, task="previous")
                elif mode == 2:
                    bad.update(by=rng.choice(("provider", "verifier", "platform", "issuer")))
                else:
                    bad[key] = rng.choice(
                        [None, False, -1, "0", [], {}, 2**32, "bad field", 0.5]
                    )
                yield encode(bad)
            yield encode(f)
            if rng.randrange(8) == 0:
                yield encode(f)

        yield from probes(event("grant", 0, epoch=epoch, deadline_ns=str(start + 120)))
        yield from probes(event("o1", 1))
        yield from probes(
            event("p1", 2, values=[rng.randint(-15, 15)], expires_ns=str(start + 11))
        )
        yield from probes(event("c1", rng.choice((3, 4, 8, 9))))
        yield from probes(event("ack", 10))
        mode = rng.randrange(5)
        if mode in (0, 1):
            yield from probes(event("ask", 11, until_ns=str(start + 80)))
            if mode == 0:
                yield from probes(event("revoke", 35))
            reply = rng.choice((49, 50, 79, 80))
            yield from probes(event("reply", reply))
            yield from probes(event("o2", reply + 1, clear=rng.choice((True, False))))
            yield from probes(event("resume", reply + 1))
            yield from probes(event("p2", reply + 2, expires_ns=str(start + 95)))
            yield from probes(event("c2", reply + 3))
        elif mode == 2:
            epoch += 1
            yield encode(event("reset", 15, epoch=epoch))
        elif mode == 3:
            yield encode(event("block", 14))
            yield encode(event("clear", 15))
        yield from probes(event("finish", 89))
        yield from probes(event("effect", 90))
        yield from probes(event("verify", 90, target=rng.choice(("pass", "fail", "unknown"))))
        yield from probes(event("exit", 90))
        # Always attempt a clean retirement before the next independent delegation.
        yield encode(event("timeout", 120))
        yield encode(event("effect2", 121))
        yield encode(event("exit2", 121))
        now += 125


def check(binary):
    totals = Counter()
    for seed in range(SEED, SEED + 24):
        lines = list(events(seed))
        proc = subprocess.run(
            [binary],
            input="\n".join(lines) + "\n",
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        peer = Peer()
        for i, (line, raw) in enumerate(zip(lines, proc.stdout.splitlines(), strict=True)):
            result = parse(raw)
            reference = peer.process(line)
            if canonical(result) != canonical(reference):
                raise ValueError((seed, i + 1, line, result, reference))
            totals["events"] += 1
            totals["rejected"] += not result["ok"]
            if result["write"] is not None:
                event = json.loads(line)
                if not (
                    event["op"] == "commit"
                    and event["by"] == "writer"
                    and result["ok"]
                    and result["phase"] == "running"
                    and event["generation"] == result["generation"]
                    and result["write"]["seq"] == event["seq"]
                ):
                    raise ValueError((seed, i + 1, "unexpected write", line, result))
                totals["writes"] += 1
    if totals["writes"] < 100 or totals["rejected"] < 100:
        raise RuntimeError(f"insufficient coverage {totals}")
    print(f"seeds={SEED}..{SEED + 23}", dict(totals))


if __name__ == "__main__":
    check(sys.argv[1])
