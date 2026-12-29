"""Check the interpreted examples, including front-end diagnostics and timeouts."""

import os
import subprocess
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[2] / "tools"


def run(script, expected):
    mode = os.environ.get("WEFTLARK_CXX_STANDARD") or "26"
    check = {
        "20": "__cplusplus == 202002L",
        "23": "__cplusplus > 202002L && __cplusplus <= 202302L",
        "26": "__cplusplus > 202302L",
    }[mode]
    result = subprocess.run(
        [str(TOOLS / "repl.sh")],
        input=f"static_assert({check});\n" + (TOOLS / script).read_text(),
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
