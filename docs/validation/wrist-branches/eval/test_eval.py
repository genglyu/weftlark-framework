"""Budget, isolation, schedule and scoring checks without exposing any held-out data."""
import copy
import unittest

from design import (ROOT, digest, input_plan, np, score, steps, tests, validate_log)
from workers import call


class TestDesign(unittest.TestCase):
    def test_plan(self):
        rows, trials = list(steps()), list(tests())
        self.assertEqual((len(rows), len(trials)), (600, 780))
        self.assertEqual(len(set(r["id"] for r, _ in rows)), 600)
        self.assertEqual(len(set(t["id"] for t in trials)), 780)
        self.assertEqual(len(set(r["step_seed"] for r, _ in rows)), 240)
        self.assertEqual(len(set(r["data_seed"] for mode in ("test", "train")
                                 for r in input_plan(mode))), 280)
        self.assertEqual(sum(len(mail) for _, mail in rows), 660)
        history = {}
        for row, mail in rows:
            g, m, a = row["generation"], row["machine"], row["arm"]
            if g > 1:
                prev = history[row["prev"]]
                self.assertEqual((prev["generation"], prev["machine"]), (g - 1, m))
                self.assertEqual(prev["arm"], "S" if g == 7 and a == "F" else a)
            self.assertEqual(len(mail), 3 * (g > 1 and a == "S"))
            for sender in mail:
                self.assertNotEqual(history[sender]["machine"], m)
                self.assertEqual(history[sender]["generation"], g-1)
            history[row["id"]] = row
        for trial in trials:
            source = history[trial["step"]]
            self.assertEqual(source["machine"], trial["machine"])
            if trial["phase"] == "new" and trial["seen"] == 0:
                self.assertEqual(source["generation"], 6)
                self.assertEqual(source["tool"] + 4, trial["tool"])
            if trial["phase"] == "retest-old":
                self.assertEqual(source["generation"], 12)
                self.assertEqual(source["tool"] - 4, trial["tool"])

    def test_scoring(self):
        lab = np.array([[10, 20]] * 4 + [[-1, -1]] * 2)
        mask = np.zeros((6, 64, 64), bool)
        mask[:, 20, 14] = True
        batch = dict(label=lab, self=mask, kind=np.array([0, 0, 0, 0, 1, 2]))
        pred = [[14, 20], [14.01, 20], [20, 10], [-1, -1], [-1, -1], [14, 20]]
        groups, marks = score(batch, pred)
        self.assertEqual(groups["absent"].sum(), 2)
        self.assertEqual(marks["correct"].tolist(), [True, False, False, False, True, False])
        self.assertEqual(marks["self_error"].tolist(), [False, True, False, False, False, True])
        self.assertEqual(marks["miss"].sum(), 1)
        self.assertEqual(marks["false_positive"].sum(), 1)

    def test_worker_public(self):
        code = (ROOT / "author/policy.py").read_bytes()
        with np.load(ROOT / "public/demo.npz", allow_pickle=False) as public:
            rgb, opening, label = (public[k] for k in ("rgb", "opening", "label"))
        args = (None, rgb[:8], opening[:8], label[:8], (), 2001, False)
        original, packet, info = call(code, "step", *args)
        rerun, repeated, check = call(code, "step", *args)
        self.assertEqual((original, packet, info["log"]), (rerun, repeated, check["log"]))
        self.assertEqual(info["packet"]["sha256"], digest(packet))
        state, _, _ = call(code, "step", original, rgb[-1:], opening[-1:], label[-1:],
                            (packet,) * 3, 2002, True)
        batch_ns, pred = call(code, "batch", state, rgb, opening)
        single_ns, single = call(code, "single", state, rgb, opening)
        self.assertTrue(np.array_equal(pred, single))
        self.assertLess(max(batch_ns, single_ns), 5_000_000 * len(rgb))
        bad = copy.deepcopy(info["log"])
        bad["candidates"][-1] = bad["candidates"][0]
        with self.assertRaises(ValueError):
            validate_log(bad)
        with self.assertRaisesRegex(ValueError, "mutated state"):
            call(b"def predict(s, *_): s.clear()", "batch", state, rgb, opening)
        with self.assertRaisesRegex(ValueError, "forbidden runtime event"):
            call(b"def predict(*_): open('forbidden')", "batch", state, rgb, opening)


if __name__ == "__main__":
    unittest.main()
