"""Independent implementations must agree on combined faults and boundary times."""

import itertools
import subprocess
import sys
from copy import deepcopy
from pathlib import Path

from weftlark.lock import canonical, digest, parse
from weftlark.residual import check


def records():
    base = parse(Path("protocol/profiles/execution/residual-v1-cases.json").read_bytes())["sample"]
    top = 2**63 - 1
    for offset, t, error, ready, now, ack, quality in itertools.product(
        (0, top - 36),
        (18, 20, 21, 25, 30, 31),
        (0, 1, 4, top),
        (25, 30, 35),
        (29, 34, 35, 36),
        (None, 9, 10, 30),
        ("pass", "unknown"),
    ):
        packet = deepcopy(base)
        p, w, f = packet["prediction"], packet["write"], packet["frame"]
        for part in (p, w):
            for k in part:
                if k.endswith("_ns"):
                    part[k] = str(int(part[k]) + offset)
        w["ack_ns"] = None if ack is None else str(ack + offset)
        f.update(
            sampled_ns=str(t + offset),
            error_ns=str(error),
            ready_ns=str(ready + offset),
            quality=quality,
        )
        if quality != "pass":
            f["bands"] = None
        packet["now_ns"] = str(now + offset)
        packet["current"] = w["prediction"] = digest(canonical(p))
        yield canonical(packet)
    base["current"] = base["write"]["prediction"] = digest(canonical(base["prediction"]))
    for path in (
        (),
        ("prediction",),
        ("write",),
        ("frame",),
        ("frame", "bands", 0),
        ("prediction", "bands", 1),
    ):

        def part(obj, path=path):
            for k in path:
                obj = obj[k]
            return obj

        for field in part(base):
            for value in (None, False, 0, -1, 1.0, {}, [], "1", "a" * 64):
                packet = deepcopy(base)
                part(packet)[field] = value
                yield canonical(packet)
    # The last channel of a wide, otherwise plausible reading is decisive.
    for width in (1, 257, 4097):
        packet = deepcopy(base)
        for name in ("prediction", "frame"):
            packet[name]["bands"] = [
                dict(name=f"feature.{i}", unit="mm", low=0, high=2) for i in range(width)
            ]
        packet["current"] = packet["write"]["prediction"] = digest(
            canonical(packet["prediction"])
        )
        for low, high in ((0, 2), (-1, 2), (3, 4)):
            packet["frame"]["bands"][-1].update(low=low, high=high)
            yield canonical(packet)


def main():
    lines = list(records())
    process = subprocess.run(
        [sys.argv[1]],
        input=b"\n".join(lines) + b"\n",
        capture_output=True,
        check=True,
        timeout=60,
    )
    for i, (line, actual) in enumerate(zip(lines, process.stdout.splitlines(), strict=True)):
        expected = check(line)
        if canonical(parse(actual)) != canonical(expected):
            raise ValueError((i, line[:240], expected, actual))
    print(f"Residual 1 Rust/Python agree on {len(lines)} combined inputs")


if __name__ == "__main__":
    main()
