"""MuJoCo integration and negative controls for the selected replay executable."""

import copy
import sys
import unittest
from dataclasses import replace

from examples.python_peer import ScopedPeer
from weftlark.sim.audit import audit
from weftlark.sim.episode import Experiment, run
from weftlark.sim.evidence import DWELL, Reading, Sensors, Verifier, grade
from weftlark.sim.forecast import plan
from weftlark.sim.matrix import CHECK_DRAG, DESIGNS, cases, recovery_cases
from weftlark.sim.mechanics import TICK_NS, Fixture, MuJoCo, State
from weftlark.sim.qualification import candidate, restore, retain
from weftlark.sim.skill import Program, RecoveryProgram

NATIVE = None


def execute(setup, advisor=plan):
    r = run(NATIVE, MuJoCo(), setup, peer=ScopedPeer(setup.run), advisor=advisor)
    audit(r)
    if r["result"]["outcome"] == "success" and not r["truth"]["passed"]:
        raise AssertionError("false acceptance")
    return r


class Instruments(unittest.TestCase):
    def test_uncertainty(self):
        self.assertEqual(grade(None, 75, 1500), "unknown")
        self.assertEqual(grade(1425, 75, 1500), "pass")
        self.assertEqual(grade(1426, 75, 1500), "unknown")
        self.assertEqual(grade(1575, 75, 1500), "unknown")
        self.assertEqual(grade(1576, 75, 1500), "fail")
        with self.assertRaises(ValueError):
            Sensors(11, 0)
        with self.assertRaises(ArithmeticError):
            Sensors(0, 0).sample(State(0, 0, 0, float("inf")))

    def test_contiguous_dwell(self):
        v = Verifier()
        sample = Reading(0, 160_000, 0, 0)
        for i in range(1, DWELL):
            v.update(i * TICK_NS, sample, 0)
        self.assertFalse(v.exited)
        with self.assertRaises(ValueError):
            v.update(v.last_ns, sample, 0)
        v.update(v.last_ns + 2 * TICK_NS, sample, 0)
        self.assertFalse(v.exited)
        for _ in range(DWELL - 1):
            v.update(v.last_ns + TICK_NS, sample, 0)
        self.assertTrue(v.exited)
        self.assertEqual(v.findings(sample)["history"], "unknown")

    def test_planner_inputs(self):
        with self.assertRaises(TypeError):
            plan((State(0, 0, 0, 0),))
        self.assertEqual(plan()["selected"], "normal")


class ClosedLoop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = {}
        cls.discovery = execute(
            Experiment("practice.start", Fixture(drag=45), Sensors(0, 0), Program("normal"))
        )
        cls.habit = candidate(cls.discovery)
        for i, case in enumerate(cases(424242, 1_000_000)):
            setup = case.experiment(f"test.{i}", Program("normal"), cls.habit)
            cls.rows[case.name] = execute(setup, case.advisor())

    def test_lag_survives_terminal_success(self):
        r = self.rows["heavy.fixed"]
        self.assertTrue(r["truth"]["position"] and r["truth"]["stopped"])
        self.assertEqual(r["findings"]["history"], "fail")
        self.assertEqual(r["result"]["outcome"], "failure")

    def test_recovery(self):
        r = self.rows["heavy.review"]
        self.assertEqual(r["result"]["outcome"], "success")
        self.assertEqual(r["requests"], 1)
        self.assertEqual(r["final_program"], "gentle")
        (change,) = r["changes"]
        self.assertEqual(change["resume_ns"] - change["ask_ns"], 4 * TICK_NS)
        phases = [x["phase"] for x in r["path"] if x["phase"] in ("waiting", "review")]
        self.assertEqual(phases, ["waiting"] * 3 + ["review"])
        self.assertEqual(self.rows["heavy.retained"]["requests"], 0)
        self.assertEqual(self.rows["heavy.retained"]["result"]["outcome"], "success")

    def test_quality_and_attention(self):
        a, b = self.rows["medium.quality"], self.rows["medium.guarded"]
        self.assertEqual(a["result"]["outcome"], "success")
        self.assertEqual(b["result"]["outcome"], "success")
        self.assertGreater(a["requests"], b["requests"])
        self.assertLess(a["duration_ns"], b["duration_ns"])

    def test_incompatible_prediction(self):
        r = self.rows["shift.checked"]
        self.assertEqual(r["decisions"][0]["reason"], "poor_fit")
        self.assertFalse(r["changes"])
        self.assertEqual(r["result"]["cause"], "help_expired")
        self.assertEqual(r["result"]["outcome"], "unknown")

    def test_unobserved_load(self):
        r = self.rows["no_gauge"]
        self.assertEqual(r["result"]["outcome"], "unknown")
        self.assertTrue(r["truth"]["passed"])
        self.assertEqual(r["findings"]["target"], "unknown")
        self.assertEqual(
            [x["command"] for x in r["path"]],
            [x["command"] for x in self.rows["nominal"]["path"]],
        )
        for name in ("miss", "slip"):
            miss = self.rows[name]
            self.assertEqual(miss["result"]["outcome"], "failure")
            self.assertEqual(miss["findings"]["target"], "fail")
            self.assertLess(abs(miss["path"][-1]["tool"] - 0.12), 0.001)

    def test_incomplete_exits_and_rejections(self):
        for name, cause in [
            ("late", "help_expired"),
            ("silent", "help_expired"),
            ("cancel", "revoked"),
            ("veto", "vetoed"),
            ("missing_exit", "finished"),
        ]:
            r = self.rows[name]
            self.assertEqual(r["result"]["outcome"], "unknown")
            self.assertEqual(r["result"]["cause"], cause)
            self.assertEqual(
                r["result"]["phase"], "retiring" if name == "missing_exit" else "closed"
            )
            self.assertFalse(r["changes"])
        self.assertEqual(self.rows["veto"]["writes"], 19)
        self.assertEqual(self.rows["silent"]["path"], self.rows["late"]["path"])
        self.assertTrue(
            any(
                p["event"]["op"] == "advise" and r["result"]["code"] == "wrong_phase"
                for p, r in self.rows["late"]["events"]
            )
        )

    def test_retention(self):
        discovery = self.discovery

        def no_advisor(_):
            raise AssertionError("uncued check needed intervention")

        checks = [
            execute(
                Experiment(
                    f"practice.{d}",
                    Fixture(drag=d),
                    Sensors(0, 0),
                    Program("normal"),
                    habit=self.habit,
                ),
                no_advisor,
            )
            for d in CHECK_DRAG
        ]
        card = retain(discovery, checks)
        self.assertEqual(restore(card), self.habit)
        self.assertIsNone(self.rows["nominal.retained"]["activation"])
        self.assertIsNotNone(self.rows["heavy.retained"]["activation"])
        self.assertEqual(self.rows["nominal.retained"]["path"], self.rows["nominal"]["path"])
        # Changing a suggestion's name or hiding the offline score cannot teach a new rule.
        self.assertEqual(
            candidate(discovery | {"truth": None, "final_program": "quick", "decisions": []}),
            self.habit,
        )
        self.assertNotIn("generation", card)
        self.assertEqual(
            retain(discovery, [{**entry, "truth": None} for entry in checks]), card
        )
        for bad in [
            {"world": "physical"},
            {"generation": 1},
            {"step_um": 2500},
            {"qualified_by": card["qualified_by"] * 2},
        ]:
            with self.assertRaises(ValueError):
                restore(card | bad)
        for bad in [
            checks[:2],
            checks[:2] + checks[:1],
            checks[:2] + [discovery],
            checks[:2] + [self.rows["medium.guarded"]],
            checks[:2] + [self.rows["no_gauge"]],
        ]:
            with self.assertRaises(ValueError):
                retain(discovery, bad)

    def test_tamper(self):
        for kind in ("command", "reading", "truth", "verify", "address", "ack"):
            r = copy.deepcopy(self.rows["heavy.review"])
            if kind == "command":
                next(x for x in r["path"] if x["seq"] is None)["command"] += 1
            elif kind == "reading":
                r["path"][4]["readings"]["encoder"] += 1
            elif kind == "truth":
                r["truth"]["passed"] = False
            elif kind == "verify":
                next(p["event"] for p, _ in r["events"] if p["event"]["op"] == "verify")[
                    "target"
                ] = "unknown"
            elif kind == "address":
                r["events"][0][0]["run"] = "another"
            else:
                r["events"] = [(p, q) for p, q in r["events"] if p["event"]["op"] != "ack"]
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                audit(r)

    def test_recovery_revision(self):
        with self.assertRaises(ValueError):
            Program("fine")
        with self.assertRaises(ValueError):
            Experiment(
                "incompatible",
                Fixture(),
                Sensors(0, 0),
                RecoveryProgram("normal"),
                habit=self.habit,
            )
        self.assertTrue(set(DESIGNS["recovery"].seeds).isdisjoint(DESIGNS["full"].seeds))

    def test_recovery_controls(self):
        controls = {}
        for i, case in enumerate(recovery_cases(424242, 1_000_000)):
            setup = case.experiment(f"recovery.{i}", RecoveryProgram("gentle"), None)
            r = execute(setup, case.advisor())
            controls[case.name] = r
            self.assertEqual(r["events"][0][0]["event"]["revision"], "2")
        for name, reason in [
            ("base", "poor_fit"),
            ("model", "no_program"),
            ("step", "poor_fit"),
        ]:
            self.assertEqual(controls[name]["decisions"][0]["reason"], reason)
            self.assertEqual(controls[name]["result"]["outcome"], "unknown")
        both = controls["both"]
        self.assertEqual(both["requests"], 1)
        self.assertEqual(both["final_program"], "fine")
        self.assertEqual(both["result"]["outcome"], "success")
        self.assertGreater(controls["unchecked"]["requests"], both["requests"])
        self.assertLess(both["duration_ns"], controls["fixed"]["duration_ns"])
        self.assertTrue(controls["no_gauge"]["truth"]["passed"])
        self.assertEqual(controls["no_gauge"]["result"]["outcome"], "unknown")

    def test_step_sensitivity(self):
        for step in (500_000, 1_000_000, 2_000_000):
            fixture = replace(Fixture(drag=45), dt_ns=step)
            r = execute(Experiment(f"step.{step}", fixture, Sensors(0, 0), Program("normal")))
            self.assertEqual(r["result"]["outcome"], "success")
            self.assertTrue(r["changes"])


if __name__ == "__main__":
    NATIVE = sys.argv.pop(1)
    unittest.main()
