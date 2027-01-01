"""Compare batch, continuity and station reports with independent protocol labels."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "protocol"))
import conformance as c
from checks import test_inquiry as corpus

sys.path.pop(0)


def check(command, cases, invalid):
    rows = list(cases())
    malformed = list(invalid())
    inputs = [c.dump(data) for _, data, _ in rows] + malformed
    expected = [report for _, _, report in rows] + [
        {"error": "invalid_inquiry"} for _ in malformed
    ]
    c.check(command, inputs, expected, timeout=15, offline=True)
    mode = command[1].removeprefix("--") if len(command) > 1 else "batches"
    print(f"inquiry {mode}: {len(rows)} reports, {len(malformed)} rejected inputs")


if __name__ == "__main__":
    check([sys.argv[1]], corpus.cases, corpus.invalid_lines)
    check([sys.argv[1], "--series"], corpus.series_cases, corpus.invalid_series)
    check([sys.argv[1], "--station"], corpus.station_cases, corpus.invalid_station)
