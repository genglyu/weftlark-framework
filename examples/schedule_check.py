"""Exercise C3 on adjacent targets taken from pinned programs. Replay adapters only."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

from examples.program_audit import AXES, extract, pinned

ROOT = Path(__file__).resolve().parents[1]
LIMIT = 1300  # Deliberately between the observed maxima, not a device constraint.


def edge(initial, target, revision, limit=LIMIT):
    """One synthetic 20 ms proposal. Never infer a physical state from a command."""
    named = dict(
        profile="fixture",
        skill="cycle",
        revision=revision,
        mode="position",
        epoch=1,
        context="synthetic",
        criterion="unmeasured",
    )
    key = dict(v="0.2", resource="sim", task="check", generation=1)
    axes = [
        dict(name=f"j{i}", unit="mrad", min=-2000, max=2000, initial=v, max_step=limit)
        for i, v in enumerate(initial, 1)
    ]
    return [
        dict(
            v="0.2",
            op="configure",
            resource="sim",
            **named,
            floor=0,
            frame="joint",
            clock="sim",
            tick_ns="20000000",
            ttl_ns="40000000",
            axes=axes,
            inputs=[],
        ),
        dict(
            **key,
            op="delegate",
            by="issuer",
            at_ns="0",
            **named,
            goal="test",
            deadline_ns="60000000",
            lower=[-2000] * AXES,
            upper=[2000] * AXES,
        ),
        dict(
            **key,
            op="observe",
            by="observer",
            at_ns="1",
            clock="sim",
            context="synthetic",
            sampled_ns="1",
            error_ns="0",
            sample=1,
            clear=True,
            values=[],
        ),
        dict(
            **key,
            op="propose",
            by="provider",
            at_ns="2",
            seq=1,
            sample=1,
            values=target,
            expires_ns="40000000",
        ),
        dict(**key, op="commit", by="writer", at_ns="3", seq=1),
    ]


def threshold(initial, target):
    """Minimum uniform step admitted by the protocol is one positive unit."""
    steps = [abs(a - b) for a, b in zip(initial, target, strict=True)]
    peak = max(steps)
    return max(1, peak), [j for j, x in enumerate(steps, 1) if x == peak]


def probe(adapters, start, target, name, limit):
    exceed = {
        str(j): abs(a - b)
        for j, (a, b) in enumerate(zip(start, target, strict=True), 1)
        if abs(a - b) > limit
    }
    events = edge(start, target, name, limit)
    payload = "".join(json.dumps(e) + "\n" for e in events)
    results = [
        list(
            map(
                json.loads,
                subprocess.check_output(
                    argv, input=payload, text=True, timeout=15
                ).splitlines(),
            )
        )
        for argv in adapters
    ]
    r, other = results
    if r != other or len(r) != len(events) or not all(x["ok"] for x in r[:3]):
        raise ValueError((name, limit, results))
    if any(x["write"] is not None or x["outcome"] != "unknown" for x in r[:-1]):
        raise ValueError("premature write or verdict")
    if r[-1]["outcome"] != "unknown":
        raise ValueError("unverified outcome")
    if exceed:
        if r[3]["code"] != "step_limit" or r[4]["ok"] or r[4]["write"] is not None:
            raise ValueError("missing veto")
    elif not (r[3]["ok"] and r[4]["ok"] and r[4]["write"]["values"] == target):
        raise ValueError("expected an intact simulated write")
    return exceed, len(r)


def check(unitree, binary):
    adapters = [
        [str(binary.resolve())],
        [sys.executable, "-B", str(ROOT / "examples/python_peer.py")],
    ]
    report = dict(
        limit_mrad=LIMIT, cases=0, events=0, boundary_cases=0, boundary_events=0, groups={}
    )
    for name in ("365b.py", "365b-thick.py"):
        _, poses = extract(pinned(unitree / name))
        for mode in ("cyclic", "from_zero"):
            rejected, boundaries = [], []
            for i, target in enumerate(poses):
                start = poses[i - 1] if mode == "cyclic" else [0] * AXES
                exceed, count = probe(adapters, start, target, name, LIMIT)
                if exceed:
                    rejected.append(dict(target=i + 1, axes_mrad=exceed))
                report["cases"] += 1
                report["events"] += count
                minimum, axes = threshold(start, target)
                boundaries.append(dict(target=i + 1, minimum_mrad=minimum, axes=axes))
                for limit in (minimum - 1, minimum):
                    if limit < 1:
                        continue
                    refused, count = probe(adapters, start, target, name, limit)
                    if bool(refused) != (limit < minimum):
                        raise ValueError("inconsistent step boundary")
                    report["boundary_cases"] += 1
                    report["boundary_events"] += count
            report["groups"][name + "/" + mode] = dict(
                accepted=len(poses) - len(rejected), rejected=rejected, boundaries=boundaries
            )
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("unitree", type=Path)
    parser.add_argument("replay", type=Path)
    args = parser.parse_args()
    print(json.dumps(check(args.unitree, args.replay), indent=2, sort_keys=True))
