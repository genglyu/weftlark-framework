"""Submit existing Python Session candidates to an offline replay adapter, without a device."""

import argparse
import json
import subprocess
from collections import Counter

from examples import default_adapter
from weftlark.demo import BASE, HAND, episode
from weftlark.lock import canonical, parse

SCALE = 1_000_000
UNITS = {"m/s": "um_s", "rad/s": "urad_s", "rad": "urad"}


def quantize(values):
    return [round(v * SCALE) for v in values]


def records(resource):
    """Only the two fixed synthetic demo profiles use this explicit unit conversion."""
    profile = {"hand": HAND, "base": BASE}[resource]
    history = episode(resource)
    skill = history.skill
    common = dict(v="0.2", resource=resource)
    binding = dict(
        profile=resource + ".demo.1",
        epoch=1,
        context="synthetic.1",
        skill=skill.name,
        revision="1",
        mode="position" if resource == "hand" else "velocity",
        criterion=resource + ".result.1",
    )
    axes = [
        {
            "name": axis.name,
            "unit": UNITS[axis.unit],
            "min": round(axis.minimum * SCALE),
            "max": round(axis.maximum * SCALE),
            "max_step": round(axis.max_step * SCALE),
            "initial": 0,
        }
        for axis in profile.axes
    ]
    yield dict(
        common,
        op="configure",
        **binding,
        clock="local",
        frame=resource,
        floor=0,
        tick_ns=str(profile.tick_ns),
        ttl_ns=str(profile.freshness_ns[0][1]),
        inputs=[{"name": a["name"], "unit": a["unit"]} for a in axes],
        axes=axes,
    )
    key = dict(common, task=skill.mission.task_id, generation=skill.generation)
    yield dict(
        key,
        op="delegate",
        by="issuer",
        at_ns="0",
        **binding,
        goal=skill.mission.goal,
        deadline_ns=str(skill.deadline_ns),
        lower=[a["min"] for a in axes],
        upper=[a["max"] for a in axes],
    )
    previous = None
    sample = 0
    for decision in history.decisions:
        obs = decision.observation
        if obs != previous:
            sample += 1
            yield dict(
                key,
                op="observe",
                by="observer",
                at_ns=str(obs.arrived_ns),
                sampled_ns=str(obs.sampled_ns),
                error_ns="0",
                clock="local",
                context=binding["context"],
                sample=sample,
                clear=True,
                values=quantize(obs.values),
            )
            previous = obs
        now = str(decision.now_ns)
        candidate = decision.candidate
        if candidate is None:
            # A local refusal is retained in Episode and never becomes a command.
            yield dict(common, op="tick", by="platform", at_ns=now)
            continue
        # A legacy reference can serve several decisions. Give every proposal its own wire ID.
        seq = decision.tick + 1
        yield dict(
            key,
            op="propose",
            by="provider",
            at_ns=now,
            seq=seq,
            sample=sample,
            expires_ns=str(decision.reference.expires_ns),
            values=quantize(candidate.values),
        )
        yield dict(key, op="commit", by="writer", at_ns=now, seq=seq)
    yield dict(key, op="finish", by="provider", at_ns=str(history.decisions[-1].now_ns))


def lines(rows):
    return "".join(json.dumps(row, separators=(",", ":")) + "\n" for row in rows)


def check(adapter, resource):
    events = list(records(resource))
    proc = subprocess.run(
        [adapter], input=lines(events), text=True, capture_output=True, check=True, timeout=10
    )
    replies = [parse(line) for line in proc.stdout.splitlines()]
    writes = {}
    for event, response in zip(events, replies, strict=True):
        if response["ok"] is not True or response["outcome"] != "unknown":
            raise ValueError((event, response))
        if event["op"] == "commit":
            writes[event["seq"]] = response["write"]
        elif response["write"] is not None:
            raise ValueError("write outside commit")
    history = episode(resource)
    expected = {
        d.tick + 1: dict(
            seq=d.tick + 1,
            ends_ns=str(d.candidate.ends_ns),
            values=quantize(d.candidate.values),
        )
        for d in history.decisions
        if d.candidate
    }
    counts = Counter(e["op"] for e in events)
    if (
        canonical(writes) != canonical(expected)
        or counts["observe"] != history.summary()["distinct_observations"]
    ):
        raise ValueError("candidate, tick timing or sample mapping changed")
    if counts["tick"] != 2 or len(writes) != 7 or replies[-1]["phase"] != "retiring":
        raise ValueError("unexpected demo coverage")
    print(
        f"{resource} samples={counts['observe']} simulated_writes={len(writes)} "
        f"local_refusals={counts['tick']} outcome=unknown"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "adapter",
        nargs="?",
        default=default_adapter(),
        help="path to weftlark-replay (default: Cargo release build)",
    )
    parser.add_argument("--emit", choices=("hand", "base"))
    args = parser.parse_args()
    if args.emit:
        print(lines(records(args.emit)), end="")
    else:
        for name in ("hand", "base"):
            check(args.adapter, name)
