"""Optional one-shot Codex CLI advisor for an offline or supervisory process.

No simulator, device, ROS or controller import. A response is untrusted data.
Only the caller knows the live request, domain validator and remaining budget.
"""

import os
import shutil
import signal
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile

from .lock import canonical, digest, parse, require

MAX_OUTPUT = 128 * 1024
MAX_JOURNAL = 2 * 1024 * 1024
DISABLED = ("shell_tool", "unified_exec", "apps", "plugins", "computer_use", "image_generation")
COUNTERS = ("input_tokens", "cached_input_tokens", "output_tokens")


@dataclass(frozen=True)
class Response:
    ticket: str
    payload: bytes
    elapsed_ns: int
    usage: dict
    events: tuple


def check_events(events):
    """Require a single tool-free CLI turn, including when inspecting a saved receipt."""
    require(
        isinstance(events, (list, tuple))
        and tuple(events[:2]) == ("thread.started", "turn.started")
        and tuple(events[-2:]) == ("item.completed.agent_message", "turn.completed"),
        "bad_turn",
    )
    pending = None
    for label in events[2:-2]:
        if label in ("item.started.reasoning", "item.started.agent_message"):
            require(pending is None, "bad_turn")
            pending = label
        else:
            require(
                label == "item.completed.reasoning" and pending != "item.started.agent_message",
                "bad_turn",
            )
            pending = None
    require(pending != "item.started.reasoning", "bad_turn")


def decode(journal, ticket, elapsed_ns):
    """Accept only a completed response with no tool events. Keep no transcripts."""
    require(len(journal) <= MAX_JOURNAL, "journal_size")
    outputs = []
    events = []
    usage = {}
    complete = False
    for raw in journal.splitlines():
        event = parse(raw)
        require(isinstance(event, dict) and not complete, "bad_journal")
        kind = event.get("type")
        if kind in ("item.started", "item.completed"):
            item = event.get("item")
            require(
                isinstance(item, dict) and item.get("type") in ("reasoning", "agent_message"),
                "tool_event",
            )
            label = item["type"]
            if label == "agent_message" and kind == "item.completed":
                value = item.get("text")
                require(
                    isinstance(value, str) and 0 < len(value.encode()) <= MAX_OUTPUT,
                    "response_size",
                )
                outputs.append(value)
            events.append(kind + "." + label)
        elif kind == "turn.completed":
            complete = True
            events.append(kind)
            stats = event.get("usage", {})
            require(isinstance(stats, dict), "bad_usage")
            usage = {
                k: v for k, v in stats.items() if k in COUNTERS and type(v) is int and v >= 0
            }
        else:
            require(kind in ("thread.started", "turn.started"), "unexpected_cli_event")
            events.append(kind)
    require(complete and len(outputs) == 1, "incomplete_response")
    check_events(events)
    envelope = parse(outputs[0])
    require(
        isinstance(envelope, dict)
        and envelope.keys() == {"ticket", "answer"}
        and envelope["ticket"] == ticket
        and isinstance(envelope["answer"], dict),
        "wrong_response",
    )
    return Response(ticket, canonical(envelope["answer"]), elapsed_ns, usage, tuple(events))


class Request:
    """One logical dispatch. Use a unique host context per run and request."""

    def __init__(self, context, prompt, schema, images=(), *, budget_ns):
        self._issued = time.monotonic_ns()
        self._lock = threading.Lock()
        require(
            type(budget_ns) is int and budget_ns > 0 and isinstance(context, bytes) and context,
            "invalid_request",
        )
        require(
            isinstance(prompt, str)
            and prompt
            and isinstance(schema, dict)
            and schema.get("type") == "object",
            "invalid_prompt",
        )
        self.images = tuple(images)
        require(
            all(
                isinstance(p, bytes) and p.startswith(b"\x89PNG\r\n\x1a\n") for p in self.images
            ),
            "invalid_image",
        )
        self.context = digest(context)
        self.budget = budget_ns
        self.ticket = digest(
            canonical(
                dict(
                    context=self.context,
                    prompt=prompt,
                    schema=schema,
                    images=[digest(p) for p in self.images],
                    budget_ns=budget_ns,
                )
            )
        )
        self.prompt = (
            f"Return a single JSON object with ticket {self.ticket} and the requested answer. "
            "Use only the attached input. Do not call tools, execute code or read other files.\n"
            + prompt
        ).encode()
        self.schema = canonical(
            dict(
                type="object",
                properties=dict(ticket=dict(type="string", enum=[self.ticket]), answer=schema),
                required=["ticket", "answer"],
                additionalProperties=False,
            )
        )
        self._start = self._response = None
        self._consumed = False

    def invoke(self, *, executable="codex", timeout_s=120, effort="low", model=None):
        """Blocking external work. The process limit is distinct from the action deadline."""
        require(
            effort in ("low", "medium", "high")
            and type(timeout_s) in (float, int)
            and 0 < timeout_s <= 3600,
            "invocation_settings",
        )
        binary = shutil.which(executable)
        if not binary:
            raise FileNotFoundError("codex_executable")
        with self._lock:
            require(self._start is None, "already_dispatched")
            self._start = time.monotonic_ns()
        require(self._start - self._issued < self.budget, "late_advice")
        with TemporaryDirectory(prefix="weftlark-codex-") as tmp, TemporaryFile() as journal:
            path = Path(tmp)
            (path / "response.json").write_bytes(self.schema)
            args = [
                str(Path(binary).absolute()),
                "--ask-for-approval",
                "never",
                "exec",
                "--web-search",
                "disabled",
                "--no-subagents",
                "--ignore-user-config",
                "--no-read-memories",
                "--ephemeral",
                "--sandbox",
                "read-only",
                "--skip-git-repo-check",
                "--effort",
                effort,
                "--color",
                "never",
                "--json",
                "--output-schema",
                "response.json",
            ]
            if model is not None:
                require(
                    isinstance(model, str) and model and not model.startswith("-"),
                    "invalid_model",
                )
                args.extend(["--model", model])
            for name in DISABLED:
                args.extend(["--disable", name])
            for i, image in enumerate(self.images):
                name = f"frame-{i}.png"
                (path / name).write_bytes(image)
                args.extend(["--image", name])
            with subprocess.Popen(
                [*args, "-"],
                cwd=path,
                stdin=subprocess.PIPE,
                stdout=journal,
                stderr=subprocess.DEVNULL,
                start_new_session=(os.name == "posix"),
            ) as child:
                try:
                    child.communicate(self.prompt, timeout=timeout_s)
                except BaseException:
                    if child.poll() is None:
                        if os.name == "posix":
                            try:
                                os.killpg(child.pid, signal.SIGKILL)
                            except ProcessLookupError:
                                pass
                        else:
                            child.kill()
                    child.wait()
                    raise
                require(child.returncode == 0, "codex_failed")
            journal.seek(0)
            raw = journal.read(MAX_JOURNAL + 1)
        with self._lock:
            self._response = decode(raw, self.ticket, time.monotonic_ns() - self._start)
        return self._response

    def take(self, response, *, current, validate):
        """Only the owning supervisor calls this, once, after rereading live context.

        The validator must be side-effect free. Authority and device deadlines
        are checked separately at commit, also after this method succeeds.
        """
        with self._lock:
            require(
                not self._consumed and response is not None and response is self._response,
                "not_available",
            )
            self._consumed = True

        def fresh():
            value = current() if callable(current) else current
            require(isinstance(value, bytes) and digest(value) == self.context, "stale_context")
            require(time.monotonic_ns() - self._issued < self.budget, "late_advice")

        fresh()
        result = validate(parse(response.payload))
        fresh()
        return result
