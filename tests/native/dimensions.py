"""Cross-process group size regression. Frames are generated, never checked in."""

import subprocess
import sys

from examples.python_peer import Peer
from tests.native.differential import FRAMES, encode
from weftlark.lock import canonical, parse


def group(inputs, outputs, registers):
    """A program header and many actuator targets share one resource."""
    prefix = "robot.segment." * 4
    sensors = [{"name": f"{prefix}sensor.{i}", "unit": "urad_s"} for i in range(inputs)]
    axes = [
        dict(
            name=f"{prefix}command.{i}",
            unit="word" if i < registers else "urad_s",
            min=0,
            max=2_000_000,
            initial=0,
            max_step=1_000_000,
        )
        for i in range(outputs)
    ]
    grant = FRAMES["grant"] | {"lower": [0] * outputs, "upper": [1_500_000] * outputs}
    sample = FRAMES["o1"] | {"values": list(range(inputs))}
    targets = list(range(registers)) + [1_000_000 - i % 91 for i in range(outputs - registers)]
    targets[-1] = 999_901
    proposal = FRAMES["p1"] | {"values": targets}
    commit = FRAMES["c1"]
    yield FRAMES["config"] | {"inputs": sensors, "axes": axes}, "ok"
    yield grant | {"upper": grant["upper"][:-1] + [2_000_001]}, "out_of_scope"
    yield grant, "ok"
    yield sample | {"values": sample["values"] + [1]}, "input_count"
    yield sample, "ok"
    yield proposal | {"values": targets[:-1] + [1_500_001]}, "out_of_scope"
    yield proposal | {"values": targets[:-1] + [1_000_001]}, "step_limit"
    yield proposal | {"values": targets + [1]}, "axis_count"
    yield commit | {"at_ns": "2"}, "no_candidate"
    yield proposal, "ok"
    yield commit, targets
    yield commit, "no_candidate"


def check(binary, m, n, registers):
    rows = list(group(m, n, registers))
    lines = [encode(event) for event, _ in rows]
    proc = subprocess.run(
        [binary],
        input="\n".join(lines) + "\n",
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    peer = Peer()
    written = 0
    for i, ((_, expected), line, response) in enumerate(
        zip(rows, lines, proc.stdout.splitlines(), strict=True)
    ):
        actual = parse(response)
        if canonical(actual) != canonical(peer.process(line)):
            raise ValueError((m, n, i, "peer mismatch"))
        if isinstance(expected, list):
            written = len(response.encode())
            if not actual["ok"] or actual["write"]["values"] != expected:
                raise ValueError((m, n, i, "incomplete write"))
        elif actual["code"] != expected or actual["write"] is not None:
            raise ValueError((m, n, i, expected, actual["code"]))
    print(f"m={m} n={n} registers={registers} events={len(rows)} write_reply_bytes={written}")
    return written


def main(binary):
    sizes = [(25, 33, 8), (29, 33, 4), (1, 52, 0), (65_537, 1, 0), (3, 65_537, 8)]
    if max(check(binary, *dims) for dims in sizes) <= 65_536:
        raise ValueError("No write larger than 64 KiB")


if __name__ == "__main__":
    main(sys.argv[1])
