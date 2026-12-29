"""Offline tests only. The stand-in executable has no network or model client."""

import os
import subprocess
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from weftlark.codex import DISABLED, MAX_JOURNAL, MAX_OUTPUT, Request, decode
from weftlark.lock import Refusal, canonical

FRAME = b"\x89PNG\r\n\x1a\nsynthetic"
SCHEMA = dict(type="object", properties=dict(choice=dict(type="integer")))


def request(*, budget=10_000_000_000, context=b"run.1"):
    return Request(context, "choose", SCHEMA, (FRAME,), budget_ns=budget)


def journal(answer=None, ticket="t"):
    message = canonical(dict(answer={} if answer is None else answer, ticket=ticket)).decode()
    return [
        dict(type="thread.started"),
        dict(type="turn.started"),
        dict(type="item.completed", item=dict(type="agent_message", text=message)),
        dict(type="turn.completed", usage={"input_tokens": 4, "unrelated": "discard"}),
    ]


def dump(rows):
    return b"\n".join(map(canonical, rows))


class Records(unittest.TestCase):
    def test_ordered_attachments_and_budget_belong_to_the_request(self):
        a = request()
        self.assertEqual(a.ticket, request().ticket)
        self.assertNotEqual(a.ticket, request(context=b"run.2").ticket)
        self.assertNotEqual(a.ticket, request(budget=3).ticket)
        images = (FRAME, FRAME + b"2")
        b, c = (
            Request(b"run.1", "choose", SCHEMA, pair, budget_ns=a.budget)
            for pair in (images, images[::-1])
        )
        self.assertNotEqual(b.ticket, c.ticket)
        with self.assertRaisesRegex(Refusal, "invalid_image"):
            Request(b"x", "foo", SCHEMA, [b"file.png"], budget_ns=1)
        with self.assertRaises(Refusal):
            Request(b"x", "foo", SCHEMA, budget_ns=True)

    def test_accept_only_one_bound_final_message(self):
        rows = journal({"choice": 42})
        result = decode(dump(rows), "t", 1)
        self.assertEqual(result.payload, b'{"choice":42}')
        self.assertEqual(result.usage, dict(input_tokens=4))
        self.assertEqual(result.elapsed_ns, 1)
        for invalid in (
            rows[:-1],
            rows + rows,
            rows[:2] + rows[2:3] + rows[2:],
            journal(ticket="previous"),
            journal(answer=[]),
            journal(answer=dict(s="x" * MAX_OUTPUT)),
            [
                *rows[:2],
                dict(type="item.started", item=dict(type="command_execution")),
                *rows[2:],
            ],
            [*rows[:2], dict(type="turn.failed"), *rows[2:]],
        ):
            with self.assertRaises(ValueError):
                decode(dump(invalid), "t", 1)
        with self.assertRaisesRegex(Refusal, "journal_size"):
            decode(b" " * (MAX_JOURNAL + 1), "t", 1)
        with self.assertRaises(ValueError):
            decode(
                dump(rows).replace(b'"type":', b'"type":"thread.started","type":', 1),
                "t",
                1,
            )

    def test_exhausted_in_queue(self):
        with patch("weftlark.codex.time.monotonic_ns", side_effect=[5, 10]):
            job = request(budget=5)
            with self.assertRaisesRegex(Refusal, "late_advice"):
                job.invoke(executable=sys.executable)

    def test_strict_turn_boundaries(self):
        rows = journal()
        for invalid in (
            rows[1:],
            rows[2:],
            [*rows[:2], *rows[1:]],
            [rows[1], rows[0], *rows[2:]],
            [*rows[:2], dict(type="item.started", item=dict(type="reasoning")), *rows[2:]],
            [*rows[:-1], dict(type="turn.completed", usage=["unexpected"])],
        ):
            with self.assertRaises(Refusal):
                decode(dump(invalid), "t", 1)
        valid = [
            *rows[:2],
            dict(type="item.completed", item=dict(type="reasoning")),
            dict(type="item.started", item=dict(type="agent_message")),
            *rows[2:],
        ]
        self.assertEqual(decode(dump(valid), "t", 1).payload, b"{}")


@unittest.skipUnless(os.name == "posix", "test stub uses a POSIX executable")
class ExternalProcess(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.stub = Path(folder.name) / "stand-in"
        self.install(r"""
import json, sys
from pathlib import Path
args = sys.argv[1:]
assert args[-1] == "-" and "--json" in args and "--ephemeral" in args
assert "--no-subagents" in args and "--ignore-user-config" in args
assert args[args.index("--sandbox")+1] == "read-only"
assert args[args.index("--web-search")+1] == "disabled"
assert all(name in args for name in DISABLED)
assert sorted(str(p) for p in Path(".").iterdir()) == ["frame-0.png", "response.json"]
assert Path(args[args.index("--image")+1]).read_bytes() == FRAME
schema = json.loads(Path(args[args.index("--output-schema")+1]).read_bytes())
ticket = schema["properties"]["ticket"]["enum"][0]
prompt = sys.stdin.read()
assert ticket in prompt and prompt.endswith("choose") and "run.1" not in prompt
for event in EVENTS:
    if "item" in event:
        event["item"]["text"] = json.dumps({"ticket": ticket, "answer":{"choice":42}})
    print(json.dumps(event))
""")

    def install(self, source):
        self.stub.write_text(
            f"#!{sys.executable} -I\nDISABLED={DISABLED!r}\nFRAME={FRAME!r}\nEVENTS={journal()!r}\n"
            + source
        )
        self.stub.chmod(0o700)

    def test_response_is_specific_to_one_dispatch(self):
        job = request()
        reply = job.invoke(executable=self.stub)
        with self.assertRaisesRegex(Refusal, "already_dispatched"):
            job.invoke(executable=self.stub)
        with self.assertRaisesRegex(Refusal, "not_available"):
            job.take(replace(reply), current=b"run.1", validate=dict)
        self.assertEqual(job.take(reply, current=b"run.1", validate=lambda a: a["choice"]), 42)
        with self.assertRaisesRegex(Refusal, "not_available"):
            job.take(reply, current=b"run.1", validate=dict)

    def test_reread_on_both_sides_of_validation(self):
        for stages in ((b"new",), (b"run.1", b"new")):
            job = request()
            reply = job.invoke(executable=self.stub)
            with self.assertRaisesRegex(Refusal, "stale_context"):
                job.take(reply, current=iter(stages).__next__, validate=dict)
            with self.assertRaisesRegex(Refusal, "not_available"):
                job.take(reply, current=b"run.1", validate=dict)

    def test_validator_can_exhaust_remaining_time(self):
        # Issue, dispatch, process exit, pre-validation, post-validation.
        with patch("weftlark.codex.time.monotonic_ns", side_effect=[0, 2, 8, 9, 10]):
            job = request(budget=10)
            reply = job.invoke(executable=self.stub)
            self.assertEqual(reply.elapsed_ns, 6)
            with self.assertRaisesRegex(Refusal, "late_advice"):
                job.take(reply, current=b"run.1", validate=dict)

    def test_parser_rejection_spends_request(self):
        job = request()
        reply = job.invoke(executable=self.stub)
        with self.assertRaises(ValueError):
            job.take(reply, current=b"run.1", validate=lambda _: int("bad"))
        with self.assertRaisesRegex(Refusal, "not_available"):
            job.take(reply, current=b"run.1", validate=dict)

    def test_nonzero_exit_timeout_and_missing_executable(self):
        self.install("raise SystemExit(2)")
        with self.assertRaisesRegex(Refusal, "codex_failed"):
            request().invoke(executable=self.stub)
        self.install("import time\ntime.sleep(10)")
        with self.assertRaises(subprocess.TimeoutExpired):
            request().invoke(executable=self.stub, timeout_s=0.05)
        with self.assertRaises(FileNotFoundError):
            request().invoke(executable=self.stub.with_name("absent"))
