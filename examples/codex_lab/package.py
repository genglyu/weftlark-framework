"""Run only explicitly reviewed offline tools in the Linux comparison lab."""

import argparse
import subprocess
import tempfile
from pathlib import Path

from examples.authoring import plan, policy
from weftlark.codex import check_events
from weftlark.deliver import pack
from weftlark.lock import canonical, digest, parse, require

from . import slides

FIXTURE = Path(__file__).resolve().parents[2] / "docs" / "validation" / "codex"
REVIEWED = "8cca787ec4a5b0c0da8e7cd6a6bbc004eba816066d604dd599e70b2e7f2181f8"


def reviewed():
    receipt = parse((FIXTURE / "author.json").read_bytes())
    source = (FIXTURE / "shape.py.txt").read_bytes()
    require(receipt["sha256"] == digest(source) == REVIEWED, "unreviewed_source")
    return slides.validate(receipt["answer"] | dict(source=source.decode()))


def generate(source, logs, approved):
    """The digest comes from the reviewer, never from model-provided metadata."""
    require(digest(source) == approved, "unreviewed_source")
    with (
        tempfile.TemporaryDirectory(prefix="weftlark-shaper-") as tmp,
        tempfile.TemporaryFile() as out,
    ):
        root = Path(tmp)
        (root / "shape.py").write_bytes(source)
        # The lab exposes a minimal /dev, system binaries and this one tool.
        # Do not mount the robot workspace, account or test set.
        command = [
            "prlimit",
            "--cpu=5",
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
            tmp,
            "/job",
            "--chdir",
            "/job",
            "/usr/bin/python3",
            "-I",
            "-B",
            "-S",
            "shape.py",
        ]
        subprocess.run(command, input=canonical(logs), stdout=out, check=True, timeout=10)
        out.seek(0)
        tables = policy.candidates(out.read(plan.MESSAGE_LIMIT + 1), budget=plan.BUDGET)
    return canonical(dict(tables=tables))


def package(room, answer, approved, *, expected=None):
    _, logs = slides.public(room, expected=expected)
    answer = slides.validate(answer)
    source = answer["source"].encode()
    payload = generate(source, logs, approved)
    note = canonical({k: answer[k] for k in ("prediction", "limits")})
    for name, data in [
        ("skills/candidate", payload),
        ("tools/shape.py", source),
        ("knowledge/modes.json", note),
    ]:
        with (room / name).open("xb") as f:
            f.write(data)
    return pack(room, tools=["shape.py"], knowledge=["modes.json"])


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("room", type=Path)
    cli.add_argument("response", type=Path, nargs="?")
    cli.add_argument("--approved-sha256")
    cli.add_argument("--lab", type=Path, required=True, help="Trusted receiver directory")
    args = cli.parse_args()
    offer = slides.active_offer(args.lab)
    if args.response is not None:
        response = parse(args.response.read_bytes())
        job, _ = slides.request(args.room, expected=offer)
        check_events(response["events"])
        require(
            response["ticket"] == job.ticket
            and type(response["elapsed_ns"]) is int
            and 0 < response["elapsed_ns"] < job.budget,
            "wrong_authoring_request",
        )
        packet = package(args.room, response["answer"], args.approved_sha256, expected=offer)
    else:
        require(args.approved_sha256 is None, "missing_response")
        packet = package(args.room, reviewed(), REVIEWED, expected=offer)
    with (args.room / "proposal.json").open("xb") as f:
        f.write(packet)


if __name__ == "__main__":
    main()
