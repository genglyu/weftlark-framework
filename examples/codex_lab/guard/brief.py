"""Request independent monitor designs. The saved JSON is inert, not an import."""

import argparse
from pathlib import Path

from weftlark.codex import Request, check_events
from weftlark.lock import canonical, digest, require

TRIALS = ("a", "b", "c")
EFFORT = "high"
BUDGET_NS = 600 * 10**9
FIELDS = ("source", "method", "prediction", "limits")
SCHEMA = dict(
    type="object",
    properties={k: dict(type="string") for k in FIELDS},
    required=list(FIELDS),
    additionalProperties=False,
)
BRIEF = """Independently design a local monitor for a previously learned motion
in a simulated plant. Choose your own algorithm and constants. Deliver plain
Python 3.11 source defining decide(goal, plan, q), a concise description of the
method, one falsifiable prediction and limitations. No Markdown in source.

Two independent, lightly damped, position-controlled second-order slides start
at rest at zero. An old skill schedules a 1 s move, with a new position command
every 50 ms. The skill was qualified for other moves at its original operating
condition. Response may change, e.g. with an unknown payload. Disturbances can
also be temporary. You do not know the plant coefficients, the original or
current load, the cause, the later goals or how long a change will last.

Inputs are ordinary Python lists. Units are micrometres. goal is a pair of
integers (each from -15000 to 15000). plan is the entire precommitted schedule,
20 pairs of position setpoints from -18000 to 18000, rounded to multiples of 10.
The last four commands are the rounded goal. q is the prefix of measured pairs
rounded to the nearest 10, starting with [0,0]. Called before each command i
from 0 to 19, i=len(q)-1. Exactly plan[:i] has been applied. q[i] at i*50 ms
is the latest available measurement. No observation at 1000 ms is available.

The independent judge requires actual absolute position <=32000 throughout
the 20 sample instants, AND for BOTH axes at ALL of 850, 900, 950 and 1000 ms
absolute error <=300 and absolute instantaneous velocity <=4000 micrometres/s.
A past violation cannot be undone. Hard stops for missing measurements and
travel are always enforced by the host. An observed position error >300 at or
after 850 ms also forces exit. The judge never supplies labels to the monitor.

Return exactly a tuple of two Python bools (interrupt_now, practice_after).
1. Interrupt the old schedule immediately when warranted. Aim to catch failing
moves BEFORE the first violation, with time left for a local recovery controller
which needs at least one sample period to take over. An alarm is not a rescue.
Late alarms, missed failures and interrupting otherwise successful moves are
reported separately. Minimize unnecessary interruptions.
2. Independently judge whether to reopen practice for the next moves. This
flag is used only at exit (first interrupt, mandatory stop or final call).
Use it when the old skill is unlikely to remain adequate for other targets,
including larger goals. Refitting and checking cost several whole trials.
If no refit is requested the original table is reused. Success of subsequent
moves and unnecessary refits are both measured. You may request practice
without stopping, stop without practice, both, or neither.

The function must run on every valid prefix including the first, with signed
moves, zero commands and very small moves. No stored state, side effects, input
mutation, I/O, reflection or external data. Only math may be imported. Ordinary
builtins and helper functions are fine. Aim for under 5 ms per call on one CPU.
Use at most 16 KiB of source. Do not include an example, driver or tests.
"""


def request(slot):
    require(slot in TRIALS, "unknown_slot")
    context = canonical(dict(study="slides.guard.1", slot=slot))
    return Request(context, BRIEF, SCHEMA, budget_ns=BUDGET_NS), context


def validate(answer):
    require(
        isinstance(answer, dict)
        and answer.keys() == set(FIELDS)
        and all(type(v) is str and v.strip() and "\x00" not in v for v in answer.values())
        and len(answer["source"].encode()) <= 16384,
        "invalid_design",
    )
    return answer


def verify(slot, record):
    job, _ = request(slot)
    check_events(record["events"])
    require(
        record["ticket"] == job.ticket
        and record["effort"] == EFFORT
        and record["prompt"] == digest(job.prompt)
        and record["schema"] == digest(job.schema)
        and type(record["elapsed_ns"]) is int
        and 0 < record["elapsed_ns"] < job.budget,
        "other_request",
    )
    return validate(record["answer"])


def collect(slot, path):
    job, context = request(slot)
    # A failed invocation leaves its slot occupied. No automatic retries or selection.
    with path.open("xb") as f:
        reply = job.invoke(timeout_s=620, effort=EFFORT)
        answer = job.take(reply, current=context, validate=validate)
        record = dict(
            ticket=job.ticket,
            effort=EFFORT,
            prompt=digest(job.prompt),
            schema=digest(job.schema),
            answer=answer,
            elapsed_ns=reply.elapsed_ns,
            usage=reply.usage,
            events=reply.events,
        )
        verify(slot, record)
        f.write(canonical(record) + b"\n")
    print(slot, digest(answer["source"].encode()), reply.elapsed_ns, "ns", flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    cli.add_argument("--live", action="store_true", required=True)
    args = cli.parse_args()
    args.folder.mkdir()
    for slot in TRIALS:
        collect(slot, args.folder / f"{slot}.json")
