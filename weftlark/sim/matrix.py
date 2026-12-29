"""Prespecified paired conditions. The controller is never passed a seed or a Fixture."""

from dataclasses import dataclass, replace
from functools import partial
from random import Random

from .episode import Experiment
from .evidence import Sensors
from .forecast import plan
from .mechanics import Fixture
from .skill import Program

STEPS_NS = (500_000, 1_000_000, 2_000_000)
SEEDS = tuple(range(2026122901, 2026122913))
CHECK_DRAG = (41, 45, 49)


@dataclass(frozen=True)
class Case:
    name: str
    fixture: Fixture
    sensors: Sensors
    retained: bool = False
    slow: bool = False
    monitor: bool = True
    respect_warning: bool = True
    check_fit: bool = True
    fault: str = "none"

    def experiment(self, run, cold, cached):
        return Experiment(
            run,
            self.fixture,
            self.sensors,
            Program("gentle") if self.slow else cold,
            self.monitor,
            self.fault,
            cached if self.retained else None,
        )

    def advisor(self):
        return partial(plan, respect_warning=self.respect_warning, check_fit=self.check_fit)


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
        Case("nominal.slow", base, sensors, slow=True),
        Case("nominal.retained", base, sensors, retained=True),
        Case("heavy.fixed", heavy, sensors, monitor=False),
        Case("heavy.review", heavy, sensors),
        Case("heavy.slow", heavy, sensors, slow=True),
        Case("heavy.retained", heavy, sensors, retained=True),
        Case("medium.quality", medium, sensors, respect_warning=False),
        Case("medium.guarded", medium, sensors),
        Case("medium.retained", medium, sensors, retained=True),
        Case("shift.unchecked", shift, sensors, slow=True, check_fit=False),
        Case("shift.checked", shift, sensors, slow=True),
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
