"""Forecast 1 checks and a receiver for one serial stream of questions.

The offline checker is independent of the Rust one. Only the receiver chooses
the active question and reads the clock. Model code gets bytes and job names,
without an execution session, a plant or a grant.
"""

import json
import os
import re
import sys
from dataclasses import dataclass
from threading import Lock

from .lock import DIGEST, TOKEN, Archive, Refusal, canonical, digest, parse, require, verify

NS = re.compile("0|[1-9][0-9]{0,18}")
GRADES = ("pass", "fail", "unknown")
INVALID = "invalid_forecast"


def _matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _exact(value, *names):
    return isinstance(value, dict) and value.keys() == set(names)


def _time(value):
    require(_matches(NS, value) and int(value) < 2**63, INVALID)
    return int(value)


def _validate(packet):
    require(_exact(packet, "query", "reply", "current", "now_ns"), INVALID)
    q, r, active = packet["query"], packet["reply"], packet["current"]
    require(active is None or _matches(DIGEST, active), INVALID)
    require(
        _exact(
            q,
            "forecast",
            "pin",
            "run",
            "task",
            "generation",
            "request",
            "goal",
            "snapshot",
            "method",
            "issued_ns",
            "until_ns",
            "jobs",
        ),
        INVALID,
    )
    require(_exact(r, "forecast", "query", "choice", "predictions"), INVALID)
    choice, jobs, predictions = r["choice"], q["jobs"], r["predictions"]
    require(q["forecast"] == r["forecast"] == "1", INVALID)
    require(all(_matches(TOKEN, q[k]) for k in ("run", "task", "goal")), INVALID)
    require(all(_matches(DIGEST, q[k]) for k in ("pin", "snapshot", "method")), INVALID)
    require(type(q["generation"]) is int and 0 < q["generation"] < 2**32, INVALID)
    require(type(q["request"]) is int and 0 <= q["request"] < 2**32, INVALID)
    require(
        _matches(DIGEST, r["query"]) and (choice is None or _matches(TOKEN, choice)), INVALID
    )
    require(isinstance(jobs, list) and isinstance(predictions, list), INVALID)
    for job in jobs:
        require(
            _exact(job, "branch", "candidate", "condition")
            and all(_matches(TOKEN, v) for v in job.values()),
            INVALID,
        )
    for p in predictions:
        require(
            _exact(p, "branch", "grade", "trace")
            and _matches(TOKEN, p["branch"])
            and _matches(DIGEST, p["trace"])
            and p["grade"] in GRADES,
            INVALID,
        )
    start, end, now = map(_time, (q["issued_ns"], q["until_ns"], packet["now_ns"]))
    branches = {job["branch"]: job["candidate"] for job in jobs}
    pairs = {(job["candidate"], job["condition"]) for job in jobs}
    require(
        jobs and q["run"] not in branches and len(branches) == len(jobs) == len(pairs),
        "invalid_jobs",
    )
    key = digest(canonical(q))
    require(r["query"] == key, "wrong_query")
    require(active == key, "obsolete_forecast")
    require(end > start and now >= start, "invalid_window")
    require(now < end, "expired_forecast")
    grades = {p["branch"]: p["grade"] for p in predictions}
    require(
        len(grades) == len(predictions) and grades.keys() <= branches.keys(),
        "invalid_predictions",
    )
    if choice is not None:
        require(choice in branches.values(), "unknown_candidate")
        require(grades.keys() == branches.keys(), "incomplete_forecast")
        require(
            all(grades[b] == "pass" for b, name in branches.items() if name == choice),
            "inadmissible",
        )
    return dict(error=None, stage="review" if q["request"] else "plan", hint=choice)


def check(data):
    """Check one wire record. This offline function does not inspect artifacts."""
    try:
        packet = parse(data)
    except (ValueError, RecursionError):
        code = INVALID
    else:
        try:
            return _validate(packet)
        except Refusal as exc:
            code = str(exc)
    return dict(error=code, stage=None, hint=None)


@dataclass(frozen=True)
class Outcome:
    candidate: str
    condition: str
    grade: str
    data: bytes


def predict(archive: Archive, question, model, select, *, budget=None, stop=None):
    """Run a bounded batch outside the receiver. Workers can replace this helper.

    model(snapshot_bytes, method_bytes, candidate, condition) returns (grade, bytes).
    select receives only outcomes for alternatives passing every declared condition.
    Stopping early always abstains. A running branch may finish late. The receiver
    independently enforces its own clock after loading evidence.
    """
    q = parse(archive.read(question))
    snapshot, method = (archive.read(q[k]) for k in ("snapshot", "method"))
    jobs = q["jobs"]
    if budget is None:
        budget = len(jobs)
    require(type(budget) is int and budget >= 0, "invalid_budget")
    reply = dict(forecast="1", query=question, choice=None, predictions=[])
    results = []
    failed = set()
    for job in jobs:
        if len(results) >= budget or (stop is not None and stop()):
            return reply
        name, condition = job["candidate"], job["condition"]
        grade, data = model(snapshot, method, name, condition)
        require(grade in GRADES and isinstance(data, bytes), "invalid_outcome")
        results.append(Outcome(name, condition, grade, data))
        if grade != "pass":
            failed.add(name)
        trace = job | dict(query=question, grade=grade, data=archive.put(data))
        reply["predictions"].append(
            dict(branch=job["branch"], grade=grade, trace=archive.put(canonical(trace)))
        )
    eligible = tuple(row for row in results if row.candidate not in failed)
    if eligible:
        reply["choice"] = select(eligible)
    return reply


class Rehearsal:
    """One active question at a time for a pinned task and generation.

    The caller supplies a trusted Lock 1 inspection of installed artifacts,
    a monotonic execution clock and the actual scope's cutoff. Supersede or
    retire the question on a state change, cancellation or loss of authority.
    Use separate instances for independent requests. Restart drops replies.
    """

    def __init__(self, archive: Archive, inspection, *, task, generation, goal, clock):
        verify(**inspection)
        self._archive = archive
        self._clock = clock
        self._base = dict(
            forecast="1",
            pin=inspection["pin"],
            run=inspection["binding"]["run"],
            task=task,
            generation=generation,
            goal=goal,
        )
        require(
            parse(archive.read(inspection["pin"])) == inspection["binding"], "wrong_binding"
        )
        self._lock = Lock()
        self._active = None
        self._serial = 0

    def ask(self, *, snapshot, method, jobs, request, until_ns):
        """Issue a fresh batch. Each pair names just one candidate and condition."""
        require(isinstance(snapshot, bytes) and isinstance(method, bytes), "invalid_artifacts")
        pairs = tuple(jobs)
        refs = dict(snapshot=self._archive.put(snapshot), method=self._archive.put(method))
        with self._lock:
            issued = str(self._clock())
            while True:
                self._serial += 1
                # Reserve a distinct serial across processes and cold restarts.
                prefix = f"branch.{self._base['pin']}.{self._serial}"
                table = [
                    dict(branch=f"{prefix}.{i}", candidate=name, condition=case)
                    for i, (name, case) in enumerate(pairs)
                ]
                q = (
                    self._base
                    | refs
                    | dict(
                        issued_ns=issued, until_ns=str(until_ns), request=request, jobs=table
                    )
                )
                raw = canonical(q)
                key = digest(raw)
                empty = dict(forecast="1", query=key, choice=None, predictions=[])
                _validate(dict(query=q, reply=empty, current=key, now_ns=issued))
                self._archive.put(raw)
                try:
                    os.link(self._archive.root / key, self._archive.root / prefix)
                except FileExistsError:
                    continue
                self._active = key
                return key

    def retire(self):
        with self._lock:
            self._active = None

    def accept(self, question, reply):
        """Return (decision, audit packet). At most one consumer can succeed."""
        q = parse(self._archive.read(question))
        r = parse(canonical(reply))
        packet = dict(query=q, reply=r, current=question, now_ns=q["issued_ns"])
        _validate(packet)
        for key in ("pin", "snapshot", "method"):
            self._archive.read(q[key])
        jobs = {j["branch"]: j for j in q["jobs"]}
        for p in r["predictions"]:
            record = parse(self._archive.read(p["trace"]))
            expect = jobs[p["branch"]] | dict(query=question, grade=p["grade"])
            require(
                _exact(record, *expect, "data")
                and all(record[k] == v for k, v in expect.items()),
                "wrong_trace",
            )
            self._archive.read(record["data"])
        with self._lock:
            packet.update(current=self._active, now_ns=str(self._clock()))
            result = _validate(packet)
            self._active = None
            return result, packet


if __name__ == "__main__":
    for line in sys.stdin.buffer:
        print(json.dumps(check(line)), flush=True)
