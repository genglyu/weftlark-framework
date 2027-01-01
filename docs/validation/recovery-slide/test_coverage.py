"""Receiver contract boundary tests."""
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from examples.transfer_lab.coverage import Coverage, FIT_POINTS, response, encloses


def calibration():
    return [[u,v,u,v] for u,v in FIT_POINTS]


class CoverageTests(unittest.TestCase):
    def test_rounding_and_bounds(self):
        self.assertEqual(response((50,0,0),(1,0)), 0)
        self.assertEqual(response((50,0,0),(-3,0)), -2)
        self.assertTrue(encloses([(0,0),(4,4)],[(4,0)]))
        self.assertFalse(encloses([(0,0)],[(1,0)]))

    def test_missing_and_invalid(self):
        self.assertEqual(Coverage.build(calibration(), [], contract_confirmed=True).check((0,0),(0,0)), "unproved")
        self.assertEqual(Coverage.build(calibration(), [[0,0,0,0]], contract_confirmed=False).check((0,0),(0,0)), "unproved")
        self.assertEqual(Coverage.build(calibration(), [[0,0,True,0]], contract_confirmed=True).check((0,0),(0,0)), "unproved")

    def test_shift_and_contradiction(self):
        rows = [[20,20,32,20],[30,30,42,30],[40,40,40,40]]
        cov = Coverage.build(calibration(), rows, contract_confirmed=True)
        self.assertEqual(cov.check((50,50),(50,50)), "supported")
        self.assertEqual(cov.check((25,25),(25,25)), "possibly_affected")
        self.assertEqual(cov.check((True,0),(0,0)), "invalid")
        bad = rows + [[25,25,25,25]]
        self.assertEqual(Coverage.build(calibration(), bad, contract_confirmed=True).check((0,0),(0,0)), "unproved")

    def test_single_rectangle_limit(self):
        # A second unseen patch at (50,50) leaves these readings unchanged.
        cov = Coverage.build(calibration(), [[20,20,32,20],[30,30,42,30],[40,40,40,40]], contract_confirmed=True)
        self.assertEqual(cov.check((50,50),(50,50)), "supported")
        self.assertGreater(abs((50+12)-50), 4)

    def test_signed_noise_and_drift(self):
        from examples.transfer_lab.coverage import horizontal
        model = (100, 0, 0)
        for shift in (-3, 3):
            e = horizontal(model, [[20,0,20+shift,0],[30,0,30+shift,0]])
            self.assertIsNotNone(e)
            self.assertFalse(e.necessarily_outside((25,0)))
        self.assertIsNotNone(horizontal(model, [[20,0,21,0]]))
        self.assertIsNone(horizontal(model, [[20,0,32,0],[30,0,17,0]]))
        self.assertIsNone(horizontal(model, [[20,0,32,0],[25,0,25,0],[30,0,42,0]]))

    def test_unmeasured_and_uncertain(self):
        cov = Coverage.build(calibration(), [[20,20,32,20],[30,30,42,30],[40,40,40,40]], contract_confirmed=True)
        self.assertEqual(cov.check((50,50),(50,50)), "supported")
        self.assertEqual(cov.check((50,50),(0,0)), "uncertain_position")
        empty_positive = Coverage.build(calibration(), [[0,0,0,0]], contract_confirmed=True)
        self.assertEqual(empty_positive.check((1,1),(1,1)), "possibly_affected")
        self.assertEqual(empty_positive.check((0,0),(0,0)), "supported")

    def test_small_rectangle_enumeration(self):
        from itertools import combinations_with_replacement
        from examples.transfer_lab.coverage import Explanation
        points = [(x,y) for x in range(3) for y in range(3)]
        rectangles = [(a,b,c,d) for a,b in combinations_with_replacement(range(3),2)
                      for c,d in combinations_with_replacement(range(3),2)]
        for inside in ((), ((0,0),), ((0,0),(2,2))):
            for outside in ((), ((1,1),), ((2,0),(0,2))):
                possible = [(a,b,c,d) for a,b,c,d in rectangles
                            if all(a<=x<=b and c<=y<=d for x,y in inside)
                            and all(not (a<=x<=b and c<=y<=d) for x,y in outside)]
                if not possible:
                    continue
                e = Explanation((100,0,0), inside, outside)
                for x,y in points:
                    expected = not any(a<=x<=b and c<=y<=d for a,b,c,d in possible)
                    self.assertEqual(e.necessarily_outside((x,y)), expected)


class FallbackTests(unittest.TestCase):
    def test_partial_missing_cannot_hide_contradiction(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from fallback import contradictory
        self.assertTrue(contradictory([None, [10, 10]], [[0, 0, 0, 0], [0, 0, 15, 10]]))
        self.assertTrue(contradictory([None], []))
        self.assertFalse(contradictory([None, [10, 10]], [[0, 0, 0, 0], [0, 0, 14, 10]]))


if __name__ == "__main__":
    unittest.main()
