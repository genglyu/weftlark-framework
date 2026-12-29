"""Offline reviewer and prefix-only IPC. No CLI invocation, device or simulator."""

import select
import subprocess
import tempfile
from contextlib import ExitStack, contextmanager
from pathlib import Path

from weftlark.lock import canonical, digest, parse, require

from . import repair

# Explicit local approvals. The response itself cannot authorize execution.
APPROVED = {
    "a": "3b50149d197dd012e3fcb2c15d12006cf6fe7487367c71ce7a54dfcfa56bdae4",
    "a1": "5a944ab002c1b2103a29de9d4b7535e290c14e6dd56a8027ab28fb102aa77ff3",
    "b": "176e6451baf2df7dfe577d03d40a7099d8c5eadc705660e1379e10b8f3bdb00c",
    "c": "45aa78ea3ee0553f4e084ba66b0d571b47fdb321a7e654cdb5a6f88030dbc69f",
}
CONTENDERS = ("a1", "b", "c")


def source(slot):
    require(slot in APPROVED, "unreviewed_design")
    raw = repair.fixed(slot[:-1]) if slot.endswith("1") else repair.original(slot)
    require(digest(raw) == APPROVED[slot], "unreviewed_design")
    return raw


def command(directory):
    return [
        "prlimit",
        "--cpu=900",
        "--as=268435456",
        "--fsize=524288",
        "--nofile=64",
        "--",
        "bwrap",
        "--die-with-parent",
        "--new-session",
        "--unshare-all",
        "--clearenv",
        "--ro-bind",
        "/usr",
        "/usr",
        "--symlink",
        "usr/bin",
        "/bin",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--ro-bind",
        directory,
        "/job",
        "--chdir",
        "/job",
        "/usr/bin/python3",
        "-I",
        "-S",
        "-B",
        "worker.py",
    ]


def packet(goal, schedule, readings):
    def pair(x, limit, scale):
        return len(x) == 2 and all(
            type(v) is int and abs(v) <= limit and v % scale == 0 for v in x
        )

    require(
        pair(goal, 15000, 1)
        and len(schedule) == 20
        and all(pair(u, 18000, 10) for u in schedule)
        and 0 < len(readings) <= 20
        and all(pair(q, 32000, 10) for q in readings)
        and list(readings[0]) == [0, 0],
        "bad_monitor_input",
    )
    return canonical([goal, schedule, readings]) + b"\n"


def call(proc, query):
    require(proc.stdin.write(query) == len(query), "monitor_write")
    proc.stdin.flush()
    require(select.select([proc.stdout], [], [], 5)[0], "monitor_timeout")
    line = proc.stdout.readline(256)
    require(line.endswith(b"\n"), "monitor_closed")
    item = parse(line)
    require(
        type(item) is list
        and len(item) == 3
        and all(type(b) is bool for b in item[:2])
        and type(item[2]) is int
        and item[2] >= 0,
        "bad_monitor_output",
    )
    return item


@contextmanager
def start(slot):
    raw = source(slot)
    with tempfile.TemporaryDirectory(prefix="weftlark-monitor-") as tmp:
        root = Path(tmp)
        (root / "monitor.txt").write_bytes(raw)
        (root / "worker.py").write_bytes(Path(__file__).with_name("worker.py").read_bytes())
        with subprocess.Popen(
            command(tmp), stdin=subprocess.PIPE, stdout=subprocess.PIPE
        ) as proc:
            try:
                yield proc
                proc.stdin.close()
                require(proc.wait(timeout=5) == 0 and not proc.stdout.read(1), "monitor_exit")
            finally:
                if proc.poll() is None:
                    proc.kill()


@contextmanager
def group(slots=CONTENDERS):
    with ExitStack() as stack:
        yield {slot: stack.enter_context(start(slot)) for slot in slots}
