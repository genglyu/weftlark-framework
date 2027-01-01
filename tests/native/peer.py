"""Compare the read-only peer CLI with the protocol's independent two-bay checks."""

import subprocess
import sys
from copy import deepcopy
from itertools import permutations
from pathlib import Path

# Use the pinned protocol's standalone test imports, just as unittest discover does.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "protocol"))
import conformance as c
from checks import test_peer

sys.path.pop(0)


def variants(sample):
    deliveries = sample["deliveries"]
    for order in permutations(deliveries):
        yield dict(sample, deliveries=list(order))
    yield dict(sample, deliveries=[])
    for role in test_peer.ROLES:
        rest = [d for d in deliveries if d["fact"]["predicate"] != role]
        yield dict(sample, deliveries=rest)
        for change in (dict(roots=None), dict(until_ns=sample["now_ns"])):
            data = deepcopy(sample)
            test_peer.update_facts(data, role, **change)
            yield data
    for field in ("raw", "roots"):
        data = deepcopy(sample)
        test_peer.update_facts(data, "witness", **{field: data["question"][field]})
        yield data
    for change in (
        dict(alignment=None),
        dict(independence=None),
        dict(until_ns=sample["now_ns"]),
    ):
        data = deepcopy(sample)
        data["question"].update(change)
        yield test_peer.bind(data)
    # Contradict one relay, both relays, or the timing of a shared camera frame.
    data = deepcopy(sample)
    data["deliveries"][0]["fact"]["support"] = ["bay.right"]
    yield data
    data = deepcopy(sample)
    test_peer.update_facts(data, "anchor", support=["bay.right"])
    yield data
    data = deepcopy(sample)
    test_peer.update_facts(data, "relative", sampled_ns="91", latest_ns="92")
    yield data
    for received in ("89", "101"):
        data = deepcopy(sample)
        data["deliveries"][0]["received_ns"] = received
        yield data


def check(binary):
    cases = list(test_peer.support_cases())
    matrix = len(cases)
    sample = c.read("examples/cooperation/peer-example.json")
    cases.extend((x, test_peer.review(x)) for x in variants(sample))
    lines = [c.dump(data) for data, _ in cases]
    lines.extend(
        (c.dump(dict(sample, grant="allow")), lines[0].replace('"via":', '"via":"x","via":', 1))
    )
    result = subprocess.run(
        [binary],
        input="\n".join(lines) + "\n",
        text=True,
        capture_output=True,
        check=True,
        timeout=15,
    )
    replies = list(map(c.load, result.stdout.splitlines()))
    if len(replies) != len(lines):
        raise AssertionError((len(replies), len(lines)))
    for row, (data, expected) in enumerate(cases):
        actual = replies[row]
        want = dict(
            expected, error=None, question=c._id(data["question"]), now_ns=data["now_ns"]
        )
        # No extra control or clearance fields can accompany a read-only finding.
        fields = want.keys() | {"shared_raw", "shared_roots", "reasons"}
        if actual.keys() != fields or c.dump({key: actual[key] for key in want}) != c.dump(
            want
        ):
            raise AssertionError((row + 1, want, actual))
    for actual in replies[len(cases) :]:
        if actual != {"error": "invalid_peer"}:
            raise AssertionError(actual)
    print(
        f"peer: {matrix} support combinations, {len(cases) - matrix} variants, {len(lines) - len(cases)} rejected inputs"
    )


if __name__ == "__main__":
    check(sys.argv[1])
