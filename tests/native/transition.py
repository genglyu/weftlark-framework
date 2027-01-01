"""Compare the two offline decoders across combined timing and shape changes."""

import itertools
import subprocess
import sys
from copy import deepcopy

from tests.test_transition import sample
from weftlark.lock import canonical, digest, parse
from weftlark.transition import check


def records():
    data = sample()
    top = 2**63 - 1
    for offset, cost, slack, answer, grade in itertools.product(
        (0, top - 60),
        (2, 6, 15, top),
        (0, 2, 12, 14, 25, top),
        (None, -1, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11),
        ("pass", "unknown", "fail"),
    ):
        intent = data["intent"].copy()
        for field in ("opened_ns", "until_ns", "limit_ns", "deadline_ns"):
            intent[field] = str(offset + int(intent[field]))
        intent.update(transfer_ns=str(cost), recovery_ns=str(slack))
        key = digest(canonical(intent))
        frame = data["checks"][0]["frame"] | dict(release=grade, sampled_ns=str(offset + 19))
        reply = (
            None
            if answer is None
            else dict(intent=key, arrived_ns=str(offset + 10 + answer), recommend=True)
        )
        item = dict(
            current=key, frame=frame, reply=reply, phase="running", now_ns=str(offset + 20)
        )
        yield canonical(dict(intent=intent, checks=[item]))
    q = data["intent"] | dict(transfer_ns="16", limit_ns="60")
    key = digest(canonical(q))
    for t, delay, entry, release, path, maintenance in itertools.product(
        range(33, 44),
        range(3),
        ("pass", "fail", "unknown"),
        ("pass", "fail"),
        ("pass", "unknown"),
        ("pass", "fail"),
    ):
        steps = deepcopy(data["checks"])
        for event in steps:
            event["current"] = key
        steps[1]["reply"]["intent"] = key
        f = steps[-1]["frame"] | dict(
            sample=4,
            sampled_ns=str(t - delay),
            error_ns="0",
            entry=entry,
            release=release,
            path=path,
            maintain=maintenance,
        )
        item = steps[-1] | dict(frame=f, now_ns=str(t))
        transfer = [dict(write=dict(seq=3, starts_ns="32", ends_ns="34"), check=item)]
        yield canonical(dict(intent=q, checks=steps, transfer=transfer))
    data["transfer"] = transfer
    for path in [
        ("intent",),
        ("checks", 0),
        ("checks", 1, "frame"),
        ("checks", 1, "reply"),
        ("transfer", 0),
        ("transfer", 0, "write"),
        ("transfer", 0, "check"),
    ]:

        def node(obj, path=path):
            for key in path:
                obj = obj[key]
            return obj

        for key in node(data):
            for v in [None, [], {}, True, 1.0, 0, -1, 2**32, "", "01", "é", str(top + 1)]:
                copy = deepcopy(data)
                node(copy)[key] = v
                yield canonical(copy)
    yield from (b"{}", b"null", b"1", b"\xff", b'{"a":1,"a":2}', b"", b"[")


def main(program):
    raw = list(records())
    output = subprocess.run(
        [program], input=b"\n".join(raw) + b"\n", check=True, capture_output=True, timeout=30
    ).stdout.splitlines()
    for line, actual in zip(raw, output, strict=True):
        expected = check(line)
        if canonical(parse(actual)) != canonical(expected):
            raise AssertionError((line, actual, expected))
    print(f"Transition 1: {len(raw)} generated records agree")


if __name__ == "__main__":
    main(sys.argv[1])
