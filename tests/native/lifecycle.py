"""Probe the two lifecycle reviewers with out-of-corpus records."""

import copy
import json
import random
import subprocess
import sys
from pathlib import Path

from examples.lifecycle_peer import identity, reply
from protocol import conformance
from weftlark.lock import canonical, parse

SEED = 20261230
MAX = 2**63 - 1


def paths(value, prefix=()):
    if isinstance(value, dict | list):
        for k in value if isinstance(value, dict) else range(len(value)):
            yield from paths(value[k], (*prefix, k))
    yield prefix


def corrupt(base):
    for path in paths(base):
        if not path:
            continue
        for error in (None, True, [], {}, -1, 2**32, "00", str(2**63), 1.5):
            changed = copy.deepcopy(base)
            parent = changed
            for k in path[:-1]:
                parent = parent[k]
            parent[path[-1]] = error
            yield changed


def sample(traces):
    return json.loads(next(traces())[2][0])


def windows():
    base = sample(conformance.use_traces)
    rng = random.Random(SEED)
    yield from corrupt(base)
    for i in range(512):
        data = copy.deepcopy(base)
        for check in [data["first"], *data["watch"]]:
            check["bound_ns"] = str(rng.choice([0, 1, 1666666, 1666667, 2000000, MAX]))
            check["at_ns"] = str(int(check["at_ns"]) + rng.randint(-2, 2))
        if i % 4 == 0:
            data["actual"] = None
        yield data
    for offset in (0, 2**53, MAX - 100000000):
        data = copy.deepcopy(base)
        for k in ("accepted_ns", "expires_ns", "deadline_ns", "plan_until_ns"):
            data["intent"][k] = str(int(data["intent"][k]) + offset)
        pin = identity(data["intent"])
        for item in [data["first"], *data["watch"]]:
            item["current"] = pin
            item["at_ns"] = str(int(item["at_ns"]) + offset)
            for f in item["facts"].values():
                for k in ("arrived_ns", "lower_ns", "upper_ns", "until_ns"):
                    f[k] = str(int(f[k]) + offset)
        data["actual"].update(intent=pin, at_ns=str(offset + 41000000))
        yield data
    for size in (1, 32, 257):
        data = copy.deepcopy(base)
        src = data["intent"]["requirements"]
        for n in range(size):
            name = "predicate" * 8 + str(n)
            src[name] = src["heading"]
            data["first"]["facts"][name] = data["first"]["facts"]["heading"]
        data["first"]["facts"].pop(name)
        pin = identity(data["intent"])
        for item in [data["first"], *data["watch"]]:
            item["current"] = pin
        data["actual"]["intent"] = pin
        yield data


def fleets():
    base = sample(conformance.membership_traces)
    rng = random.Random(SEED + 1)
    yield from corrupt(base)
    for _ in range(256):
        data = copy.deepcopy(base)
        events = data["events"]
        group = [rng.choice(events) for _ in range(32)]
        data["events"] = [*events[:3], *group, *events[3:]]
        yield data
    for size in (1, 8, 64, 1024):
        d = copy.deepcopy(base)
        scope = identity(d["scope"])
        d["events"] = []
        for i in range(size):
            name = "cell." + str(i)
            member = dict(incarnation=1, manifest=identity(name))
            d["events"].append(
                dict(
                    scope=scope,
                    at_ns="1",
                    op="join",
                    member=name,
                    until_ns="40" if i % 2 else "50",
                    **member,
                )
            )
            s = dict(
                scope=scope,
                job="task." + str(i),
                plan=identity(i),
                members={name: member},
                claims=[name],
                until_ns="55",
            )
            d["events"].append(dict(scope=scope, at_ns="2", op="bind", selection=s))
        d["events"].sort(key=lambda e: e["at_ns"])
        d["events"].append(dict(scope=scope, at_ns="40", op="tick"))
        yield d


def compare(binary, profile, cases):
    lines = [json.dumps(d, separators=(",", ":")).encode() for d in cases]
    answers = subprocess.run(
        [binary], input=b"\n".join(lines) + b"\n", stdout=subprocess.PIPE, check=True
    ).stdout.splitlines()
    for i, (line, received) in enumerate(zip(lines, answers, strict=True)):
        want = reply(profile, line)
        got = parse(received)
        if canonical(want) != canonical(got):
            raise AssertionError((profile, i, want, got, line[:256]))
    print(f"{profile}: {len(lines)} independent comparisons")


def churn(binary):
    """512 two-member tasks. The domain clock is synthetic and roles are fixed."""
    scope = sample(conformance.membership_traces)["scope"]
    domain = identity(scope)
    events = []

    def add(t, op, **fields):
        events.append(dict(scope=domain, at_ns=str(t), op=op, **fields))

    def assign(i, new=False):
        a, b, slot = f"a.{i}", f"b.{i}", f"slot.{i}"
        return dict(
            scope=domain,
            job=("retry." if new else "task.") + str(i),
            plan=identity(i),
            until_ns="180",
            claims=[a, b, slot],
            members={
                a: dict(incarnation=2 if new else 1, manifest=identity(a)),
                b: dict(incarnation=1, manifest=identity(b)),
            },
        )

    order = list(range(512))
    random.Random(SEED + 2).shuffle(order)
    for i in order:
        for name, instance in assign(i)["members"].items():
            silent = i % 4 == 1 and name.startswith("b.")
            add(1, "join", member=name, until_ns="40" if silent else "200", **instance)
    for i in order:
        add(2, "bind", selection=assign(i))
    for i in order:
        if i % 4:
            continue
        name = f"a.{i}"
        add(3, "leave", member=name, incarnation=1)
        add(3, "join", member=name, incarnation=2, manifest=identity(name), until_ns="200")
        add(3, "renew", member=name, incarnation=1, until_ns="300")
        add(3, "bind", selection=assign(i, True))
    add(40, "tick")
    for i in order:
        original = assign(i)
        ref = dict(job=original["job"], pin=identity(original))
        add(41, "check", **ref)
        if i % 4:
            continue
        proof = {name: identity([ref, name]) for name in original["claims"]}
        members = {k: proof[k] for k in original["members"]}
        if i % 8:
            del members[f"b.{i}"]
        add(
            41,
            "release",
            **ref,
            members=members,
            claims=proof,
            sampled_ns="40",
            until_ns="90",
            clear="pass",
        )
        add(41, "bind", selection=assign(i, True))
    record = json.dumps(dict(scope=scope, events=events), separators=(",", ":")).encode()
    result = subprocess.run([binary], input=record, stdout=subprocess.PIPE, check=True)
    (response,) = result.stdout.splitlines()
    got = parse(response)
    assert canonical(got) == canonical(reply("membership", record))
    assert len(got["available"]) == 896 and len(got["held"]) == 1536
    assert len(got["active"]) == 320 and len(got["retiring"]) == 192
    for i in order:
        job = ("retry." if i % 8 == 0 else "task.") + str(i)
        assert got["held"][f"slot.{i}"] == job
        assert (job in got["active"]) == (i % 8 == 0 or i % 4 >= 2)
    print(
        f"churn: {len(events)} events, 1024 participants, 320 active, 192 retiring, 1536 held"
    )


if __name__ == "__main__":
    root = Path(sys.argv[1])
    compare(root / "weftlark-use", "use", windows())
    compare(root / "weftlark-membership", "membership", fleets())
    churn(root / "weftlark-membership")
