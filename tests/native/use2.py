"""Cross-check guarded use with long shared-source names and independent time oracles."""

import copy
import json
import sys
from itertools import islice, product

from examples.lifecycle_peer import identity, reply
from protocol import conformance
from tests.native.lifecycle import MAX, corrupt, sample

FAILURES = {"guard_lost", "guard_changed", "inactive"}


def encode(data):
    return json.dumps(data, separators=(",", ":")).encode()


def source(i):
    return "upstream." * 8 + f"{i:04d}"


def guarded(size=1, offset=0):
    """Keep Use 1 facts, then bind every guard to one common source and contract."""
    data = sample(conformance.use_traces)
    intent = data["intent"]
    for key in ("accepted_ns", "expires_ns", "deadline_ns", "plan_until_ns"):
        intent[key] = str(int(intent[key]) + offset)
    # Reverse insertion order and mix local and interned names.
    names = ["z", *map(source, reversed(range(size))), "authority"]
    contract = identity("clock.contract")
    intent["use"] = "2"
    intent["guards"] = {
        name: dict(
            source="clock",
            contract=contract,
            since_ns=str(offset),
            mode="interlock" if name == "authority" else "invariant",
        )
        for name in names
    }
    pin = identity(intent)
    actual = data["actual"]
    actual.update(intent=pin, at_ns=str(int(actual["at_ns"]) + offset))
    for check in [data["first"], *data["watch"]]:
        for fact in check["facts"].values():
            for key in ("lower_ns", "upper_ns", "arrived_ns", "until_ns"):
                fact[key] = str(int(fact[key]) + offset)
        now = int(check["at_ns"]) + offset
        check.update(current=pin, at_ns=str(now))
        check["coverage"] = {
            name: dict(
                seal=identity(dict(guard=name, intent=pin)),
                proof=identity([name, now]),
                basis="monitor",
                intact="pass",
                from_ns=str(offset),
                through_ns=str(now),
                protected_until_ns=str(now + int(check["bound_ns"]) + 1),
            )
            for name in names
        }
    return data


def expected(data, index=0, reason="ok", name=None):
    """A written report survives refusal. Recovery never restarts a failed watch."""
    raw = encode(data)
    offset = int(data["intent"]["accepted_ns"])
    decisions = []
    # Unchanged Use 1 supervision deadlines in ms, even when protection is shorter.
    for i, deadline in enumerate((50, 58, 65, 72)):
        why = "ok"
        if reason != "ok" and i >= index:
            why = reason if i == index else "inactive"
        decisions.append(
            dict(
                open=True,
                verdict="pass" if why == "ok" else "fail" if why in FAILURES else "unknown",
                reason=why,
                condition=name if i == index else None,
                next_ns=str(offset + deadline * 1_000_000) if why == "ok" else None,
            )
        )
    receipt = "denied" if decisions[0]["reason"] != "ok" else "confirmed"
    want = dict(
        error=None,
        first=decisions[0],
        watch=decisions[1:],
        actual=dict(state="written", reason=receipt),
    )
    return raw, want


def conflicts():
    """Inject all 8³ combinations at each review, preserving lower-priority faults."""
    changes = {
        "ok": {},
        "guard_uncovered": dict(protected_until_ns=None),
        "guard_unknown": dict(intact="unknown"),
        "guard_gap": dict(through_ns="0"),
        "guard_indirect": dict(basis="directory"),
        "guard_lost": dict(intact="fail"),
        "guard_changed": dict(seal="0" * 64),
        "guard_missing": {},
    }
    base = guarded()
    for index, faults in product(range(4), product(changes, repeat=3)):
        data = copy.deepcopy(base)
        cover = [data["first"], *data["watch"]][index]["coverage"]
        issues = []
        for name, reason in zip(list(cover), faults, strict=True):
            if reason != "ok":
                issues.append((reason not in FAILURES, name, reason))
            if reason == "guard_missing":
                del cover[name]
                continue
            for fault, fields in changes.items():
                cover[name].update(fields)
                if reason == fault:
                    break
        _, name, reason = min(issues, default=(False, None, "ok"))
        yield expected(data, index, reason, name)


def cases():
    for offset, index, span, tail in product(
        (0, 2**53 + 1, MAX - 100_000_000), range(4), (-1, 0, 1), (-1, 0, 1)
    ):
        data = guarded(offset=offset)
        check = [data["first"], *data["watch"]][index]
        now = int(check["at_ns"])
        entry = check["coverage"][source(0)]
        entry["through_ns"] = str(now + span)
        entry["protected_until_ns"] = str(now + int(check["bound_ns"]) + tail)
        if span:
            yield expected(data, index, "guard_gap", source(0))
        elif tail <= 0:
            yield expected(data, index, "guard_uncovered", source(0))
        else:
            yield expected(data)

    for size in (2, 257, 1024):
        data = guarded(size)
        yield expected(data)
        cover = data["watch"][1]["coverage"]
        last = source(size - 1)
        del cover[last]
        yield expected(data, 2, "guard_missing", last)
        cover["authority"]["basis"] = "directory"
        cover["z"]["intact"] = "fail"
        cover[source(0)]["seal"] = cover["z"]["seal"]
        yield expected(data, 2, "guard_changed", source(0))

    base = guarded()
    raw = encode(base)
    for bad in (
        encode(sample(conformance.use_traces)),
        raw.replace(b'"use":"2"', b'"use":"1"'),
        raw.replace(b'"coverage":', b'"coverage":{},"coverage":', 1),
        raw.replace(b'"z":', b'"orphan":', 1),
    ):
        yield bad, dict(error="invalid_use", first=None, watch=None, actual=None)
    for changed in corrupt(base):
        yield encode(changed), None


def compare(binary, lines):
    count = 0
    while batch := list(islice(lines, 64)):
        answers = []
        for raw, want in batch:
            peer = reply("use2", raw)
            if want is not None:
                assert conformance.dump(want, sort_keys=True) == conformance.dump(
                    peer, sort_keys=True
                ), (count, want, peer, raw[:256])
            answers.append(peer)
            count += 1
        # Reject duplicate keys and distinguish JSON booleans from integers.
        conformance.check(
            [binary, "--use2"],
            [raw.decode() for raw, _ in batch],
            answers,
            timeout=10,
            offline=True,
        )
    return count


def check(binary):
    count = compare(binary, cases())
    combinations = compare(binary, conflicts())
    # Neither a new record nor one retagged as legacy may lose its guards silently.
    raw = encode(guarded())
    legacy = [raw, raw.replace(b'"use":"2"', b'"use":"1"')]
    answers = [reply("use", item) for item in legacy]
    assert all(answer["error"] == "invalid_use" for answer in answers)
    conformance.check(
        [binary], [item.decode() for item in legacy], answers, timeout=10, offline=True
    )
    print(
        f"use2: {count} independent comparisons, {combinations} guard combinations, {len(legacy)} downgrade rejections"
    )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable Python assertions")
    check(sys.argv[1])
