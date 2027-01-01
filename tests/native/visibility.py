"""Strictly compare the independent protocol labels with the offline Rust adapters."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "protocol"))
import conformance as c
from checks import test_visibility as corpus

sys.path.pop(0)


def check(command, cases, invalid, error):
    valid = list(cases())
    bad = list(invalid())
    lines = [c.dump(data) for _, data, _ in valid] + bad
    wants = [out for _, _, out in valid] + [dict(error=error) for _ in bad]
    c.check(command, lines, wants, timeout=15, offline=True)
    mode = command[-1] if len(command) > 1 else "active"
    print(f"{mode}: {len(valid)} reports, {len(bad)} rejected inputs")


if __name__ == "__main__":
    check(
        [sys.argv[1], "--use2-starts"],
        corpus.start_cases,
        corpus.invalid_starts,
        "invalid_starts",
    )
    check([sys.argv[2], "--view"], corpus.view_cases, corpus.invalid_view, "invalid_view")
    check([sys.argv[2]], corpus.active_cases, corpus.invalid_active, "invalid_visibility")
