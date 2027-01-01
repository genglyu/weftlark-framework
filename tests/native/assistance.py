"""Compare the asynchronous read, handoff, Use 2, result and route independently."""

import subprocess
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "protocol"))
import conformance as c
from checks import test_assistance as corpus

sys.path.pop(0)


def check(binary):
    cases = list(corpus.cases())
    lines = [c.dump(data) for _, data, _ in cases]
    lines.extend(corpus.invalid_lines())
    run = subprocess.run(
        [binary],
        input="\n".join(lines) + "\n",
        text=True,
        capture_output=True,
        check=True,
        timeout=15,
    )
    replies = list(map(c.load, run.stdout.splitlines()))
    if len(replies) != len(lines):
        raise AssertionError((len(lines), len(replies)))
    channels = Counter()
    for (name, _, expected), actual in zip(cases, replies[: len(cases)], strict=True):
        if actual.keys() != expected.keys() | {"reasons"} or not isinstance(
            actual["reasons"], list
        ):
            raise AssertionError((name, actual))
        for key, want in expected.items():
            got = actual[key]
            if c.dump(got, sort_keys=True) != c.dump(want, sort_keys=True):
                raise AssertionError((name, key, want, got))
        channels[actual["channel"]] += 1
    for reply in replies[len(cases) :]:
        if reply != {"error": "invalid_assistance"}:
            raise AssertionError(reply)
    print(
        f"assistance: {len(cases)} histories, {len(lines) - len(cases)} rejected inputs, "
        f"channels {dict(channels)}"
    )


if __name__ == "__main__":
    check(sys.argv[1])
