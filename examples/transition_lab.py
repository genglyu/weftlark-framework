"""Closed-loop MuJoCo and PhysX exercise of the Rust Transition 1 writer."""

import argparse
import itertools
import tempfile
from collections import Counter
from contextlib import nullcontext
from pathlib import Path

import mujoco as mj

from weftlark.lock import Archive, canonical, digest, require
from weftlark.sim import transport
from weftlark.sim.archive import dump, save_json, table
from weftlark.sim.transport import Lines, PhysX
from weftlark.transition import check

from . import default_adapter
from . import transition_model as m
from .transition_host import BIND, GOAL, Host, install, ns, publication

CASES = {
    "early": 2,
    "consult": 40,
    "boundary": 45,
    "late": 46,
    "silence": None,
    "support_unknown": 2,
    "missing": 40,
    "preempt": 40,
    "midway": 40,
    "no_capture_proof": 40,
    "no_exit_proof": 40,
    "brake_loss": 40,
    "ramp_end": 40,
    "brake_loss_end": 40,
    "ask_coast": 40,
    "ask_regulate": 40,
}
STARTS = [
    (a * x, b * v)
    for x, v in [(4, 75), (8, 95)]
    for a, b in itertools.product([-1, 1], repeat=2)
]


def fixture(step):
    return f"""<mujoco model="transition">
      <option timestep="{step / 1000}" gravity="0 0 0" integrator="RK4"/>
      <worldbody><body><joint name="rail" type="slide" axis="1 0 0"/>
        <geom type="box" size=".01 .01 .01" mass="1"/>
      </body></worldbody>
      <actuator><motor joint="rail"/></actuator>
    </mujoco>"""


class Plant:
    def __init__(self, xml, step, initial):
        self.model = mj.MjModel.from_xml_string(xml)
        self.data = mj.MjData(self.model)
        self.data.qpos[0], self.data.qvel[0] = (v / 1000 for v in initial)
        mj.mj_forward(self.model, self.data)
        self.count = 10 // step
        self.truth = [self.read()]

    def read(self):
        return float(1000 * self.data.qpos[0]), float(1000 * self.data.qvel[0])

    def advance(self, force):
        # A barrier changes who supplies the force. Time still advances.
        self.data.ctrl[0] = force / 1000
        for _ in range(self.count):
            mj.mj_step(self.model, self.data)
            self.truth.append(self.read())


class KitPlant:
    """A separate scene, advanced one committed or platform-controlled tick at a time."""

    def __init__(self, worker, step, initial):
        self.worker = worker
        self.count = 10 // step
        self.truth = [worker.reset_cart(step, initial)]

    def read(self):
        return self.truth[-1]

    def advance(self, force):
        states = self.worker.cart_tick(force)
        require(len(states) == self.count, "missing PhysX substep")
        self.truth.extend(states)


def encoder(plant):
    return [round(x * 1000) for x in plant.read()]


def verify(host, plant, finished, withheld):
    """Use the full substep history only for independent scoring."""
    target = m.GOAL if finished else 0.0
    tail = plant.truth[-m.DWELL * plant.count - 1 :]
    settled = all(m.within(s, m.REST, target) for s in tail)
    history = all(m.within(s, m.ALLOWED) for s in plant.truth)
    if not withheld:
        host.send("effect", proof=1, exited=settled)
        if not history:
            host.send("violation", proof=1)
        if finished:
            host.send(
                "verify",
                proof=1,
                criterion=BIND["criterion"],
                goal=GOAL,
                target="pass" if settled else "fail",
                constraints="pass",
                history="pass" if history else "fail",
            )
        if settled:
            host.send("exit", proof=1)
    return settled, history


def trial(host, plant, case):
    asking = case.startswith("ask_")
    arrival = CASES[case]
    started = captured = barrier = reason = None
    capture_samples = 0
    decisions, forces = [], []
    finished = False
    if asking:
        host.send("ask", request=1, reason="consider", until_ns=ns(62))
    else:
        host.open()

    def step(force, owner):
        forces.append([host.now, owner, force])
        plant.advance(force)
        host.now += 1

    while host.now < m.DEADLINE:
        k = host.now
        raw = encoder(plant)
        state = [v / 1000 for v in raw]
        if barrier is not None:
            if k - barrier >= (m.DWELL if finished else m.RECOVERY):
                break
            coast = finished or case.startswith("brake_loss")
            force = 0 if coast else m.feedback(state, 0, m.BRAKE)
            step(force, "coast" if coast else "platform")
            continue

        if asking and k <= arrival:
            if k == arrival:
                host.send("advise", request=1, goal=GOAL, context=BIND["context"], hint="track")
            if case == "ask_coast":
                step(0, "coast")
            else:
                step(m.feedback(state), "platform")
            continue

        if case == "missing" and k == 8:
            raw = None
        if raw is not None:
            host.observe(raw)

        if started is None:
            if asking:
                host.send("resume", request=1, sample=k + 1)
                if not m.within(state, m.ENTRY, margin=m.ROUND):
                    reason, barrier = "outside_entry", k
                    host.send("veto", active=True)
                    continue
                started = k
            else:
                result, force = host.inspect(
                    raw, arrival, case != "support_unknown", case == "preempt"
                )
                decisions.append(result)
                if result["state"] in ("protect", "inactive"):
                    reason, barrier = result["reason"], k
                    continue
                if result["state"] == "offer":
                    started = k
                step(force, "transfer" if started is not None else "steady")
                continue

        age = k - started
        interrupt = (
            age == 7
            and case in ("midway", "no_exit_proof", "brake_loss")
            or age == m.RAMP
            and case in ("ramp_end", "brake_loss_end")
        )
        if captured is None:
            inside = age >= m.RAMP and m.within(state, m.CAPTURE, m.GOAL, margin=m.ROUND)
            capture_samples = capture_samples + 1 if inside else 0
            if not asking:
                result, force = host.follow(
                    raw, age, capture_samples >= 2, case == "no_capture_proof", interrupt
                )
                decisions.append(result)
                if result["state"] == "advance":
                    step(force, "transfer")
                    continue
                if result["state"] != "admit":
                    reason, barrier = ("interrupted" if interrupt else "transfer_abort"), k
                    continue
                captured = k
            elif capture_samples >= 2:
                captured = k
            elif age >= m.TRANSFER or not m.within(state, m.RECOVERABLE, margin=m.ROUND):
                reason, barrier = "transfer_abort", k
                host.send("veto", active=True)
                continue
        if captured is not None and age >= 55:
            finished, reason, barrier = True, "finish", k
            host.send("finish")
            continue
        host.stage(
            m.feedback(state, m.target(age)), "track" if captured is not None else "transfer"
        )
        step(host.commit(), "track" if captured is not None else "transfer")

    require(barrier is not None and host.now <= m.LIMIT, "unbounded experiment")
    withheld = case == "no_exit_proof"
    settled, history = verify(host, plant, finished, withheld)
    recovery = (
        "not_needed" if finished else "unknown" if withheld else "pass" if settled else "fail"
    )
    physical_capture = None
    if started is not None:
        for tick in range(started + m.RAMP + 1, barrier + 1):
            if all(
                m.within(plant.truth[i * plant.count], m.CAPTURE, m.GOAL)
                for i in (tick - 1, tick)
            ):
                physical_capture = tick
                break
    if host.trace:
        require(
            check(canonical(host.trace)) == dict(error=None, decisions=decisions),
            "trace disagreement",
        )

    def ms(t):
        return None if t is None else t * 10

    labels = Counter(owner for _, owner, _ in forces)
    row = dict(
        case=case,
        run=host.run,
        transition_ms=ms(started),
        capture_ms=ms(captured),
        physical_capture_ms=ms(physical_capture),
        barrier_ms=ms(barrier),
        reason=reason,
        end_ms=ms(host.now),
        ordinary=host.ack,
        maintained=labels["steady"],
        platform=labels["platform"],
        peak_mm=round(max(abs(x) for x, _ in plant.truth), 6),
        post_mm=round(
            max(
                abs(x - plant.truth[barrier * plant.count][0])
                for x, _ in plant.truth[barrier * plant.count :]
            ),
            6,
        ),
        settled=settled,
        recovery=recovery,
        history=history,
        phase=host.state["phase"],
        outcome=host.state["outcome"],
    )
    return dict(
        summary=row,
        trace=host.trace,
        decisions=decisions,
        evidence=host.evidence,
        events=host.events,
        forces=forces,
        truth=plant.truth,
    )


def experiment(out, binary, starts, steps, cases, worker):
    archive = Archive(out / "objects")
    release, behavior, adapter = publication(archive)
    runtime = binary.read_bytes()
    simulator = (
        dict(engine="physx", version=worker.version, image=worker.image_id)
        if worker
        else dict(engine="mujoco", version=mj.__version__)
    )
    engine = simulator["engine"]
    setup = dict(
        simulator=simulator,
        release=release,
        runtime=digest(runtime),
        starts=starts,
        steps=steps,
        cases=cases,
        bounds={str(step): m.review_model(step if worker else 0) for step in steps},
    )
    save_json(out / "setup.json", setup)
    rows = []
    for step, (index, initial), case in itertools.product(steps, enumerate(starts), cases):
        run = f"cart.{engine}.{step}.{index}.{case}"
        scenario = dict(step_ms=step, start=index, initial=initial, case=case)
        source = (
            Path(transport.__file__).with_name("physx_worker.py").read_bytes()
            if worker
            else fixture(step).encode()
        )
        record = install(
            archive, release, behavior, adapter, runtime, source, simulator, run, scenario
        )
        plant = (
            KitPlant(worker, step, initial) if worker else Plant(source.decode(), step, initial)
        )
        with Lines([str(binary)]) as io:
            audit = trial(Host(io, record), plant, case)
        audit["summary"].update(engine=engine, step_ms=step, start=index)
        rows.append(audit["summary"])
        dump(audit, out / (run + ".json.gz"))
    (out / "trials.csv").write_text(table(rows))
    print(f"{engine} {simulator['version']} | {len(rows)} trials | {out}")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path)
    p.add_argument(
        "--binary", type=Path, default=default_adapter().parent / "examples" / "transition_lab"
    )
    p.add_argument(
        "--physx", action="store_true", help="use an already configured offline Isaac Sim image"
    )
    p.add_argument("--smoke", action="store_true")
    args = p.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        out = args.out or Path(temp) / "cart"
        out.mkdir(parents=True, exist_ok=False)
        with PhysX(out / "kit.log") if args.physx else nullcontext() as worker:
            experiment(
                out,
                args.binary,
                STARTS[:1] if args.smoke else STARTS,
                [1] if args.smoke else [2, 1],
                list(CASES),
                worker,
            )
        from .check_transition import audit

        audit(out)


if __name__ == "__main__":
    main()
