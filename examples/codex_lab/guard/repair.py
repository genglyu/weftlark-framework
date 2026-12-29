"""A separate CLI request for a single mechanical edit, without evaluation data."""

import argparse
from pathlib import Path

from weftlark.codex import Request, check_events
from weftlark.lock import canonical, digest, parse, require

from . import brief, design

DIAGNOSTICS = {
    "a": "Line 114, _estimate. TypeError: _adjust() missing 1 required positional argument: 'radius'",
}
SCHEMA = dict(
    type="object",
    properties={k: dict(type="string") for k in ("old", "new")},
    required=["old", "new"],
    additionalProperties=False,
)
BRIEF = """Your Python monitor below failed its interface smoke test.
Return a minimal edit fixing ONLY the reported call error. Return a unique
literal old expression and its literal replacement new. Infer the intended
arguments yourself. Do not alter the design, add features or tune the method.
No case or performance data is available.
"""


def original(slot):
    record = parse((design.FIXTURE / f"{slot}.json").read_bytes())
    require("source" not in record["answer"], "unexpected_code")
    src = (design.FIXTURE / f"{slot}.py.txt").read_bytes()
    record["answer"]["source"] = src.decode()
    brief.verify(slot, record)
    return src


def request(slot):
    src = original(slot)
    context = canonical(dict(source=digest(src), slot=slot, stage="repair.1"))
    prompt = BRIEF + DIAGNOSTICS[slot] + "\n\n" + src.decode()
    return Request(context, prompt, SCHEMA, budget_ns=240 * 10**9), context


def changed(slot, patch):
    source = original(slot).decode()
    require(
        patch.keys() == {"old", "new"}
        and all(type(v) is str and 0 < len(v) <= 256 and "\n" not in v for v in patch.values())
        and source.count(patch["old"]) == 1
        and patch["old"] != patch["new"],
        "invalid_correction",
    )
    return source.replace(patch["old"], patch["new"]).encode()


def fixed(slot):
    job, _ = request(slot)
    record = parse((design.FIXTURE / f"{slot}.repair.json").read_bytes())
    check_events(record["events"])
    require(
        job.ticket == record["ticket"]
        and digest(job.prompt) == record["prompt"]
        and type(record["elapsed_ns"]) is int
        and 0 < record["elapsed_ns"] < job.budget,
        "wrong_correction",
    )
    return changed(slot, record["answer"])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("slot", choices=tuple(DIAGNOSTICS))
    cli.add_argument("path", type=Path)
    cli.add_argument("--live", action="store_true", required=True)
    args = cli.parse_args()
    job, context = request(args.slot)
    with args.path.open("xb") as f:
        reply = job.invoke(timeout_s=260, effort="medium")
        patch = job.take(reply, current=context, validate=lambda x: x)
        f.write(
            canonical(
                dict(
                    ticket=job.ticket,
                    prompt=digest(job.prompt),
                    answer=patch,
                    effort="medium",
                    elapsed_ns=reply.elapsed_ns,
                    usage=reply.usage,
                    events=reply.events,
                )
            )
            + b"\n"
        )
    print(args.slot, patch, digest(changed(args.slot, patch)))
