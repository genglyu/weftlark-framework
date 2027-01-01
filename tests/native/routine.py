"""Compare complete Routine 1 replies against the independent protocol reader."""

import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "protocol"))
import conformance as c
from checks import test_routine as corpus

sys.path.pop(0)


def check(binary):
    lines, replies = [], []
    for name, text, expected in corpus.cases():
        reply = corpus.review(text)
        if corpus.status(reply) != expected:
            raise AssertionError((name, expected, reply))
        lines.append(text)
        replies.append(reply)
    c.check([binary], lines, replies, timeout=15, offline=True)
    totals = Counter(r.get("error") or r["state"] for r in replies)
    print(f"routine: {len(lines)} records, {dict(sorted(totals.items()))}")


if __name__ == "__main__":
    check(sys.argv[1])
