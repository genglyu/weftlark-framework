"""Prespecified paired conditions. The controller is never passed a seed or a Fixture."""

from dataclasses import dataclass, replace
from functools import partial
from random import Random

from .episode import Experiment
from .evidence import Sensors
from .forecast import plan
from .mechanics import Fixture
from .skill import Program, RecoveryProgram

STEPS_NS = (500_000, 1_000_000, 2_000_000)
SEEDS = tuple(range(2026122901, 2026122913))
CHECK_DRAG = (41, 45, 49)
RECOVERY_SEEDS = tuple(range(846001, 846009))


@dataclass(frozen=True)
class Case:
    name: str
    fixture: Fixture
    sensors: Sensors
    retained: bool = False
    start: str | None = None
    monitor: bool = True
    respect_warning: bool = True
    check_fit: bool = True
    fault: str = "none"
    expand: bool = False
    allow_fine: bool = False

    def experiment(self, run, cold, cached):
        return Experiment(
            run,
            self.fixture,
            self.sensors,
            type(cold)(self.start) if self.start else cold,
            self.monitor,
            self.fault,
            cached if self.retained else None,
        )

    def advisor(self):
        return partial(
            plan,
            respect_warning=self.respect_warning,
            check_fit=self.check_fit,
            expand=self.expand,
            allow_fine=self.allow_fine,
        )


def cases(seed, step):
    draw = Random(seed)
    # Draw once. All policies and both engines see the same parameters at every step size.
    base = Fixture(
        dt_ns=step,
        gap=draw.uniform(0.008, 0.012),
        mass=draw.uniform(0.30, 0.40),
        drag=draw.uniform(7, 10),
    )
    heavy = replace(base, drag=draw.uniform(41, 49))
    medium = replace(base, drag=draw.uniform(25, 34))
    slip = replace(base, drag=draw.uniform(2.7, 3.3))
    shift = replace(base, drag=draw.uniform(95, 100))
    sensors = Sensors(draw.randint(-10, 10), draw.randint(-50, 50))
    return (
        Case("nominal", base, sensors),
        Case("nominal.slow", base, sensors, start="gentle"),
        Case("nominal.retained", base, sensors, retained=True),
        Case("heavy.fixed", heavy, sensors, monitor=False),
        Case("heavy.review", heavy, sensors),
        Case("heavy.slow", heavy, sensors, start="gentle"),
        Case("heavy.retained", heavy, sensors, retained=True),
        Case("medium.quality", medium, sensors, respect_warning=False),
        Case("medium.guarded", medium, sensors),
        Case("medium.retained", medium, sensors, retained=True),
        Case("shift.unchecked", shift, sensors, start="gentle", check_fit=False),
        Case("shift.checked", shift, sensors, start="gentle"),
        Case("shift.retained", shift, sensors, retained=True),
        Case("miss", replace(base, lateral=0.080), sensors),
        Case("slip", slip, sensors),
        Case("no_gauge", base, replace(sensors, camera=False)),
        Case("silent", heavy, sensors, fault="silent"),
        Case("late", heavy, sensors, fault="late"),
        Case("cancel", heavy, sensors, fault="cancel"),
        Case("veto", base, sensors, fault="veto"),
        Case("missing_exit", base, sensors, fault="missing_exit"),
    )


def recovery_cases(seed, step):
    """Retain the original disturbance distribution and change one factor per contrast."""
    base = next(c for c in cases(seed, step) if c.name == "shift.checked")
    both = replace(base, name="both", expand=True, allow_fine=True)
    return (
        replace(base, name="base"),
        replace(base, name="model", expand=True),
        replace(base, name="step", allow_fine=True),
        both,
        replace(base, name="unchecked", check_fit=False),
        replace(base, name="fixed", start="fine", allow_fine=True),
        replace(both, name="no_gauge", sensors=replace(base.sensors, camera=False)),
    )


@dataclass(frozen=True)
class Design:
    seeds: tuple[int, ...]
    steps: tuple[int, ...]
    program: type[Program] = Program

    @property
    def calibrate(self):
        return self.program is Program

    def conditions(self, seed, step):
        return cases(seed, step) if self.calibrate else recovery_cases(seed, step)

    @property
    def names(self):
        return [c.name for c in self.conditions(self.seeds[0], self.steps[0])]


DESIGNS = {
    "smoke": Design((424242,), (1_000_000,)),
    "full": Design(SEEDS, STEPS_NS),
    "recovery": Design(RECOVERY_SEEDS, STEPS_NS, RecoveryProgram),
}
