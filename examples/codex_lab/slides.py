"""Ask Codex for a tool as data. Never execute or install its reply here."""

import argparse
from pathlib import Path

from weftlark.codex import Request
from weftlark.learning import History, identity
from weftlark.lock import Archive, canonical, digest, parse, require

SCHEMA = dict(
    type="object",
    properties={
        "source": dict(type="string"),
        "prediction": dict(type="string"),
        "limits": dict(type="string"),
    },
    required=["source", "prediction", "limits"],
    additionalProperties=False,
)
BRIEF = """Build a reusable offline numerical tool for the following simulated task.
The host will supply the practice logs on stdin as a JSON array of three objects
in the same format as the samples below. Deliver Python 3.11 source as a plain
string, without Markdown, plus a concise falsifiable prediction and limitations.
Use only sys, json, math, statistics and itertools from the standard library.
No files, network, subprocesses, environment or other I/O. Print ONLY the JSON
object containing the candidate tables on stdout. The host handles packaging.
Ignore filesystem and deliver.py instructions in the brief. Your program may
calculate alternative inputs from the actual logs and must work for new pairs
of slides with different dynamics. Do not hard-code the supplied samples or
assume the two axes have identical responses. The starting position is zero.
Aim for robustness to slight changes in response and goal. There is a strict
budget of 12 tables. Use deterministic numerical methods that finish within
five CPU seconds. The evaluator is separate and will not reveal test cases.
"""
BUDGET = 240_000_000_000


def active_offer(lab):
    """Read the host's offer independently of the detached author directory."""
    from examples.authoring import plan

    job = parse((lab / "study.json").read_bytes())
    sdk = job["sdk"]
    history = History(
        Archive(lab / "objects"), None, subject=sdk, world="simulation", domain=plan.domain(sdk)
    )
    choices = history.history()
    require(
        not (lab / "practice.json").exists()
        and choices
        and identity(choices[-1]) == job["parent"]
        and history.get(job["offer"])["parent"] == job["parent"],
        "closed_offer",
    )
    return job["offer"]


def public(room, *, expected=None):
    """Only the original public brief and ordered step traces go to the model."""
    raw = (room / "offer.json").read_bytes()
    require(expected is None or digest(raw) == expected, "wrong_offer")
    manifest = parse(raw)
    task = (room / "TASK.md").read_bytes()
    inputs = [
        "AGENTS.md",
        "deliver.py",
        "robot_config/config.json",
        *[f"perception/step{i}.json" for i in range(3)],
    ]
    frozen = {k: (room / k).read_bytes() for k in inputs}
    require(
        digest(canonical({k: digest(v) for k, v in frozen.items()})) == manifest["inputs"],
        "changed_inputs",
    )
    require(
        manifest["format"] == "slide.ratios.v1" and digest(task) == manifest["brief"],
        "wrong_brief",
    )
    logs = [parse(frozen[f"perception/step{i}.json"]) for i in range(3)]
    return task.decode(), logs


def request(room, *, expected=None):
    offer = digest((room / "offer.json").read_bytes()) if expected is None else expected
    task, logs = public(room, expected=offer)
    context = canonical(dict(offer=offer, input=digest(canonical(logs))))
    prompt = BRIEF + "\n" + task + "\nPractice logs\n" + canonical(logs).decode()
    return Request(context, prompt, SCHEMA, budget_ns=BUDGET), context


def validate(answer):
    require(
        isinstance(answer, dict)
        and answer.keys() == SCHEMA["properties"].keys()
        and all(isinstance(s, str) and s.strip() and "\x00" not in s for s in answer.values())
        and len(answer["source"].encode()) <= 32768,
        "invalid_tool",
    )
    return answer


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("room", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--lab", type=Path, required=True, help="Trusted receiver directory")
    parser.add_argument("--live", action="store_true", required=True)
    args = parser.parse_args()
    require(not args.out.exists(), "fresh_output")
    job, _ = request(args.room, expected=active_offer(args.lab))
    reply = job.invoke(timeout_s=270, effort="medium")

    def current():
        return request(args.room, expected=active_offer(args.lab))[1]

    result = job.take(reply, current=current, validate=validate)
    with args.out.open("xb") as f:
        f.write(
            canonical(
                dict(
                    ticket=job.ticket,
                    answer=result,
                    elapsed_ns=reply.elapsed_ns,
                    events=reply.events,
                    usage=reply.usage,
                )
            )
            + b"\n"
        )
    print("Inert proposal", digest(result["source"].encode()), reply.elapsed_ns, "ns")


if __name__ == "__main__":
    main()
