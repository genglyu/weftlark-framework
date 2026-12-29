"""No SDK required. Test a fresh native controller in each synthetic simulation."""

import subprocess
import sys
import unittest
from pathlib import Path

from examples.authoring import policy
from examples.codex_lab import sim_pipe
from weftlark.lock import Refusal, canonical, parse


class Interface(unittest.TestCase):
    def test_warnings_precede_any_new_command(self):
        for step, position, reason in (
            (4, None, "no_state"),
            (8, [32010, 0], "travel"),
            (17, [300, 0], "position_margin"),
            (18, [0, -200], "motion_margin"),
            (19, [0, 150], "last_projection"),
            (20, None, None),
        ):
            with self.subTest(step=step):
                seen, applied = [], []

                def sense(i, seen=seen, step=step, position=position):
                    seen.append(i)
                    return position if i == step else [0, 0]

                def apply(values, seq, applied=applied):
                    applied.append(seq)
                    return True

                row = sim_pipe.drive(BINARY, policy.BASELINE, [0, 0], sense, apply)
                self.assertEqual(row["request"], reason)
                self.assertEqual(len(row["writes"]), step)
                self.assertEqual(applied, list(range(1, step + 1)))
                self.assertEqual(seen, list(range(min(20, step + 1))))

    def test_rejected_write_never_retries(self):
        fired = []

        def apply(values, seq):
            fired.append(seq)
            return False

        with self.assertRaisesRegex(Refusal, "no_receipt"):
            sim_pipe.drive(BINARY, policy.BASELINE, [0, 0], lambda i: [0, 0], apply)
        self.assertEqual(fired, [1])

    def test_stale_input_or_receipt_ends_this_instance(self):
        packet = dict(table=policy.BASELINE, goal=[1000, -1000])
        sample = dict(tick=0, position=[0, 0])
        for messages, sent in (
            ([packet, sample | {"tick": 1}], 0),
            ([packet, sample | {"truth": [0, 0]}], 0),
            ([packet, sample, {"ack": 2}], 1),
            ([packet, sample], 1),
            ([packet | {"goal": [15001, 0]}], 0),
        ):
            with self.subTest(messages=messages[1:]):
                result = subprocess.run(
                    [BINARY, "--simulation"],
                    input=b"".join(canonical(m) + b"\n" for m in messages),
                    capture_output=True,
                    timeout=5,
                )
                self.assertEqual(result.returncode, 1)
                events = [parse(x) for x in result.stdout.splitlines()]
                self.assertEqual(sum("commit" in r for r in events), sent)
                self.assertFalse(any("retired" in r or r.get("sense") == 1 for r in events))


if __name__ == "__main__":
    BINARY = Path(sys.argv.pop(1)).resolve(strict=True)
    unittest.main()
