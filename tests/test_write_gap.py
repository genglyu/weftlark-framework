"""Small exhaustive oracle for the integer sweep, independent of the SLAM archive."""

import unittest
from itertools import product

from examples.check_write_gap import profile


class WriteGapTest(unittest.TestCase):
    def test_every_nanosecond(self):
        # Unsorted units, simultaneous checks, notice after the horizon, empty
        # intervals, the start and end of the sweep, and unavailable notices.
        units = [(0, 5), (1, 0), (2, 2), (3, 2)]
        for gap, lag in product(range(5), (None, 0, 1, 2, 3, 6, 20)):
            end = 5 + gap
            for offset in range(gap + 1):
                rows = []
                for f in range(end + 1):
                    missed = []
                    for i, c in units:
                        known = lag is not None and f + lag <= c + offset
                        if not known and f <= c + gap:
                            missed.append(i)
                    rows.append(missed)
                counts = list(map(len, rows))
                peak = max(counts)
                first = counts.index(peak)
                expected = dict(
                    fixed=counts[2],
                    peak=peak,
                    first_peak_ns=first if peak else "",
                    nonzero_ticks=sum(map(bool, counts)),
                    possible_ticks=end + 1,
                    weighted_ticks=sum(counts),
                    peak_units=" ".join(f"{i:02d}" for i in rows[first]),
                )
                result, _ = profile(units, gap, lag, offset, 2, end)
                self.assertEqual(result, expected, (gap, lag, offset))

    def test_single_tick_at_a_large_epoch(self):
        start = 2**53 + 1
        for delta in (-1, 0, 1):
            w = start + 1
            state, _ = profile([(9, start)], 1, 1, 1, w + delta, w + 1)
            self.assertEqual(state["fixed"], int(delta == 0))
            self.assertEqual(state["first_peak_ns"], w)
            self.assertEqual(state["weighted_ticks"], 1)
