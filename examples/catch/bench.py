"""Same trigger, deadlines and witness for both physics engines."""

from dataclasses import asdict, dataclass
from pathlib import Path

from weftlark.lock import canonical, digest
from weftlark.sim import native
from weftlark.sim.native import Attention, Reading, Run

from . import judge, policy
from .policy import MS, REVIEW, STEP, Catch

PERIOD = STEP / 1e9
STEPS = judge.END // STEP + 1
DEADLINE = 400 * MS
LOWER = 0.069
FAULTS = {
    "normal",
    "pulse",
    "glare",
    "stuck",
    "silent",
    "covered",
    "dim",
    "delayed",
    "slip",
    "lost_proof",
    "stuck_proof",
}


@dataclass(frozen=True)
class Scene:
    height_mm: int = 250
    x_mm: int = 0
    fault: str = "normal"

    def __post_init__(self):
        if self.fault not in FAULTS:
            raise ValueError(self.fault)


def configuration():
    return dict(
        v="0.2",
        op="configure",
        resource="catcher",
        profile="gates.1",
        frame="bench",
        clock="fixed",
        epoch=1,
        floor=0,
        skill="optical.catch",
        revision="1",
        criterion="lower.range.40ms.3",
        context="lamp.1",
        mode="position",
        tick_ns=str(STEP),
        ttl_ns=str(160 * MS),
        inputs=[dict(name="trigger", unit="gray8")],
        axes=[
            dict(name="left", unit="um", min=-72000, max=-29000, initial=-72000, max_step=8600),
            dict(name="right", unit="um", min=29000, max=72000, initial=72000, max_step=8600),
        ],
    )


def behavior(program):
    return dict(
        skill=Path(policy.__file__).read_bytes(),
        monitor=Path(__file__).read_bytes(),
        verifier=Path(judge.__file__).read_bytes(),
        memory=canonical(asdict(program)),
        model=None,
        planner=None,
        arbiter=None,
    )


def environment(plant, scene):
    import _weftlark

    adapter = Path(__file__).with_name(plant.name + "_plant.py").read_bytes()
    return dict(
        runtime=Path(_weftlark.__file__).read_bytes(),
        adapter=adapter,
        transport=Path(native.__file__).read_bytes(),
        plant=canonical(
            {"engine": plant.name, "version": plant.version, "model": digest(plant.description)}
        ),
        calibration=canonical(
            {
                "lower_m": LOWER,
                "direction": [0, 1, 0],
                "ambient": 20,
                "white": 235,
                "range_sensor_m": [0, 0, 0.120],
                "resolution_um": 50,
                "ledge_side_rays_m": [0.200, 0.025, 0.045, 0.150],
                "ledge_resolution_um": 1,
            }
        ),
        scenario=canonical(asdict(scene)),
    )


class Experiment:
    """At most one high-level diagnostic scan, after local escalation."""

    def __init__(self, plant, scene, program):
        self.plant = plant
        self.scene = scene
        self.skill = Catch(program)
        self.witness = judge.Witness()
        self.reads = self.checked = self.attempts = self.ranges = 0
        self.delayed = []
        self.attention = []
        self.barriers = []
        self.trajectory = []
        self.ledges = []
        self.events = []

    def lower(self):
        f = self.scene.fault
        self.checked += 1
        if f == "lost_proof":
            return None
        if f == "stuck_proof":
            return True, 31000
        present = self.plant.ray(0.0, LOWER)
        depth = 0
        if present:
            self.ranges += 1
            depth = round(self.plant.range_m() / 0.00005) * 50
        return present, depth

    def sense(self, now):
        if now == 0 or judge.START <= now <= judge.END:
            self.witness.observe(now, self.lower())
        if self.skill.trigger is not None:
            return None
        self.attempts += 1
        f = self.scene.fault
        if f == "silent":
            return None
        self.reads += 1
        white = self.plant.ray(0.0, self.skill.program.ray_mm / 1000)
        if f == "covered":
            white = False
        elif (
            f == "stuck"
            or (f == "glare" and 10 * MS <= now <= 18 * MS)
            or (f == "pulse" and now == 10 * MS)
        ):
            white = True
        value = (125 if f == "dim" else 235) if white else 20
        reading = Reading((value,), now)
        if f == "delayed":
            self.delayed.append(reading)
            return self.delayed.pop(0) if now >= 100 * MS else None
        return reading

    def decide(self, now, reading):
        if now == judge.END:
            grade = self.witness.grade(STEP)
            if grade != "pass":
                return Attention("miss" if grade == "fail" else "no_witness", REVIEW)
        return self.skill.step(now, reading)

    def hold(self, reason):
        # Both plants keep the most recent kinematic setpoints on a barrier.
        self.barriers.append(reason)

    def inspect(self, now, reason):
        # A separate, more expensive supervisor sees a 9 x 9 binary projection.
        # It has no writer and its advice is never treated as a task result.
        rows = [
            [self.plant.ray(x / 1000, z / 1000) for x in range(-80, 81, 20)]
            for z in range(40, 281, 30)
        ]
        self.attention.append(dict(at_ns=now, reason=reason, mask=rows))

    def execute(self, archive, name, *, parent=None, release=None):
        c = configuration()
        b = behavior(self.skill.program)
        if release is None:
            release = archive.publish(c, b, parent=parent)
        env = environment(self.plant, self.scene)
        archive.put(self.plant.description)
        pin = archive.prepare(release, c, env, world="simulation", run=name)
        run = Run(
            archive,
            pin,
            b | env,
            task="catch",
            goal="inside",
            generation=1,
            deadline_ns=DEADLINE,
            lower=[a["min"] for a in c["axes"]],
            upper=[a["max"] for a in c["axes"]],
            sense=self.sense,
            decide=self.decide,
            apply=self.plant.apply,
            barrier=self.hold,
            audit=self.events.append,
        )
        self.plant.attach(run)
        try:
            for index in range(STEPS):
                if self.scene.fault == "slip" and index * STEP == 240 * MS:
                    self.plant.disturb()
                self.plant.advance(index)
                now = (index + 1) * STEP
                self.trajectory.append((now, self.plant.truth()))
                if index >= STEPS - 3:
                    self.ledges.append((now, self.plant.ledge_positions_um()))
                if len(self.attention) < len(run.requests):
                    self.inspect(now, run.requests[-1])
            final = self.final = self.lower()
            assessment = self.witness.assessment(
                STEPS * STEP,
                STEP,
                final,
                stopped=(not run.uncertain and judge.still(self.ledges, STEP)),
            )
            verdict = run.complete(STEPS, assessment)
        finally:
            self.plant.detach()
        truth = judge.offline(self.trajectory)
        # Clearance to both ledges during the stroke, before and after each
        # integration step. This privileged signal is for offline grading only.
        stroke = [e["now"] for e in self.events if e["op"] == "commit"]
        margin = None
        if stroke:
            z_mm = [
                p[2] * 1000 for t, p in self.trajectory if stroke[0] <= t <= stroke[-1] + STEP
            ]
            margin = round(min(min(z_mm) - 69, 126 - max(z_mm)), 3)
        result = dict(
            engine=self.plant.name,
            version=self.plant.version,
            run=name,
            release=release,
            pin=pin,
            scene=asdict(self.scene),
            program=asdict(self.skill.program),
            trigger_ns=self.skill.trigger,
            start_ns=self.skill.start,
            reads=self.reads,
            attempts=self.attempts,
            witness_queries=self.checked,
            range_queries=self.ranges,
            ledge_queries=4 * len(self.ledges),
            presence_only=self.witness.presence(STEP) == "pass" and bool(final and final[0]),
            attention=len(self.attention),
            requests=run.requests,
            diagnostic_rays=81 * len(self.attention),
            dispatches=run.dispatched,
            receipts=run.receipts,
            grade=verdict,
            clearance_mm=margin,
            truth=truth,
            false_release=verdict == "success" and not truth,
            final_mm=round(self.trajectory[-1][1][2] * 1000, 2),
        )
        return result


def episode(factory, archive, scene, program, name, **options):
    plant = factory(scene)
    trial = Experiment(plant, scene, program)
    row = trial.execute(archive, name, **options)
    evidence = canonical(
        dict(
            result=row,
            events=trial.events,
            truth=trial.trajectory,
            checks=trial.witness.window,
            ledges=trial.ledges,
            initial=trial.witness.initial,
            final=trial.final,
            diagnostics=trial.attention,
            barriers=trial.barriers,
        )
    )
    return row | {"evidence": archive.put(evidence)}
