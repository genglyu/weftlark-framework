"""Check the interpreted examples, including front-end diagnostics and timeouts."""

import subprocess
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[2] / "tools"


def run(script, expected):
    result = subprocess.run(
        [str(TOOLS / "repl.sh")],
        input=(TOOLS / script).read_text(),
        text=True,
        capture_output=True,
        timeout=15,
        check=True,
    )
    if result.stderr or result.stdout.strip().splitlines() != expected:
        raise RuntimeError((script, result.stdout, result.stderr))


if __name__ == "__main__":
    idle = "ok running none unknown writes=0 barriers=0"
    run(
        "revoke.repl",
        [idle] * 3
        + [
            "ok retiring revoked unknown writes=0 barriers=1",
            "wrong_phase retiring revoked unknown writes=0 barriers=1",
        ],
    )
    run(
        "skill.repl",
        [idle] * 3
        + [
            "ok running none unknown writes=1 barriers=0",
            "ok waiting none unknown writes=1 barriers=1",
            "ok review none unknown writes=1 barriers=1",
            "ok review none unknown writes=1 barriers=1",
            "ok running none unknown writes=1 barriers=1",
            "ok running none unknown writes=1 barriers=1",
            "ok running none unknown writes=2 barriers=1",
        ],
    )
