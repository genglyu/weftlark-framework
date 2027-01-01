"""Independent learners, calibrated transfer, a three-way merge and a group policy.

Build weftlark-wire first from crates/Cargo.toml with --release --target-dir target.
All programs and instruments in this example are synthetic. Every trial gets a fresh
binding and unique simulation ID.
"""

import argparse
import csv
import inspect
import subprocess
import uuid
from dataclasses import asdict
from pathlib import Path
from statistics import median

from examples import default_adapter
from examples.collective_bench import Axes, Case, config, controller, execute, measure
from weftlark.collective import (
    CollectiveHistory,
    Conflict,
    common_base,
    export_git,
    merge,
    method,
    package,
    receipt,
)
from weftlark.industrial import SEQUENCE, IndustrialHistory, cycle
from weftlark.learning import identity
from weftlark.lock import Archive, Refusal, canonical, digest, parse, require

GATE = [Case("gate", (x,), (30,), 2) for x in (9, 44, 73)]
BAY = [Case("bay", (x,), (14,), 2) for x in (21, 50, 81)]
PINCH = [Case("pinch", v, (25, -14), 1) for v in ((2, 4), (10, 3), (0, 8))]
CROSS = [Case("cross", (end,), (2,), 1) for end in (4, 7, 11)]


def calibrate(order, signs, home_samples):
    # Only the measurement of a known zero and the declared axis convention.
    zero = tuple(median(axis) for axis in zip(*home_samples, strict=True))
    return Axes(order, signs, zero)


def imitate(frame, written, fit):
    return [x - mark for x, mark in zip(fit.decode(written), frame, strict=True)]


def binary_check(binary, record):
    response = subprocess.run(
        [binary], input=canonical(record) + b"\n", capture_output=True, timeout=10, check=True
    )
    result = parse(response.stdout)
    require(
        result
        == dict(
            error=None, binding_id=record["pin"], release_id=record["binding"]["release_id"]
        ),
        "lock_disagreement",
    )


class SimulatedApprovals:
    """Only used with this synthetic example. Never represents a real operator."""

    def __init__(self):
        self.ledger = {}

    def simulate(self, history, request, reviewer="simulated.reviewer", verdict="approve"):
        require(history.scope["world"] == "simulation", "wrong_world")
        require(history.get(request)["world"] == "simulation", "wrong_world")
        proof = history.archive.put(canonical(dict(simulated=True, case=request)))
        record = dict(request=request, reviewer=reviewer, verdict=verdict, report=proof)
        self.ledger[request] = history.store(record)


class Learner:
    def __init__(self, root, binaries, name, unit, plant, roles=None, *, approvals=None):
        self.name = name
        self.bin = binaries
        self.roles = roles or {}
        self.plant = plant
        self.samples = [[z + e for z in plant.zero] for e in (-1, 0, 1)]
        self.fit = calibrate(plant.order, plant.signs, self.samples)
        self.archive = a = Archive(root / name)
        self.adapter = canonical(dict(order=plant.order, signs=plant.signs, unit=unit))
        self.calibration = canonical(dict(subject=name, home=self.samples))
        self.structure = a.put(self.adapter)
        self.interface = a.put(canonical(dict(task="offset", unit=unit, axes=len(plant.order))))
        domain = canonical(
            dict(
                subject=name,
                interface=self.interface,
                structure=self.structure,
                calibration=digest(self.calibration),
                members=self.members(),
            )
        )
        self.approvals = approvals
        self.skill = canonical(
            dict(
                sequence=SEQUENCE,
                implementation=inspect.getsource(cycle),
                actions=inspect.getsource(execute),
                policy=inspect.getsource(controller),
                axes=inspect.getsource(Axes),
            )
        )
        args = (a, binaries / "weftlark-learn", binaries / "weftlark-collective")
        opts = dict(subject=name, world="simulation", domain=domain, snapshot=self.snapshot)
        if approvals is None:
            require(unit == "deg" and not self.roles, "approval_required")
            self.h = CollectiveHistory(*args, part="memory", **opts)
        else:
            self.h = IndustrialHistory(
                *args,
                tree=digest(self.skill),
                policy=b"review.agv.simulation.1",
                lookup=approvals.ledger.get,
                **opts,
            )
        self.events = 0
        self.ctx = self.snapshot()
        self.config = config(name, identity(self.ctx), unit, len(plant.order))
        self.reviews = []
        self.rows = []
        self.runs = []
        self.replay_hash = digest((binaries / "weftlark-replay").read_bytes())
        first = self.publish({}, self.fit, None)
        self.accept(
            self.h.packet("seed", first, previous=None, actor="owner", reason=b"fixture")
        )
        self.initial = first

    def accept(self, packet, **pins):
        if self.approvals is not None:
            # Observe a real refusal before adding the fixture's simulated decision.
            old = self.h.history()
            request = self.h.request(packet, **pins)
            expect_refusal("approval_required", self.h.append, packet, **pins)
            require(old == self.h.history(), "premature_selection")
            self.approvals.simulate(self.h, request)
        return self.h.append(packet, **pins)

    def members(self):
        return [peer.h.member(role) for role, peer in sorted(self.roles.items())]

    def snapshot(self):
        return dict(
            **self.h.scope,
            interface=self.interface,
            structure=self.structure,
            adapter=self.archive.put(self.adapter),
            calibration=self.archive.put(self.calibration),
            members=self.members(),
        )

    def publish(self, slots, fit, parent):
        behavior = dict(
            skill=self.skill,
            memory=None,
            monitor=inspect.getsource(execute).encode(),
            verifier=inspect.getsource(measure).encode(),
            planner=None,
            arbiter=None,
            model=None,
        )
        behavior[self.h.part] = package(self.archive, self.ctx, slots, canonical(asdict(fit)))
        return self.archive.publish(self.config, behavior, parent=parent)

    def run(self, release, case, *, teaching=None, selected=None):
        a = self.archive
        run = uuid.uuid4().hex
        env = dict(
            runtime=canonical(dict(replay=self.replay_hash, scope="1", base="0.2")),
            adapter=self.adapter,
            calibration=self.calibration,
            transport=b"scope.lines",
            plant=canonical(asdict(self.plant)),
            scenario=canonical(dict(case=asdict(case), teaching=teaching)),
        )
        pin = a.prepare(release, self.config, env, world="simulation", run=run)
        raw = {k: a.read(v) if v else None for k, v in self.h.get(release)["artifacts"].items()}
        if selected is not None:
            self.h.inspect(selected, pin, raw | env)
        record = a.claim_simulation(pin, raw | env)
        binary_check(self.bin / "weftlark-lock", record)
        unit = parse(raw[self.h.part])
        require(unit["context"] == identity(self.snapshot()), "wrong_context")
        fit = Axes(**self.h.get(unit["local"]))
        key = unit["portable"].get(case.slot)
        rule = self.h.get(key) if key else [0] * len(fit.order)

        def authorized():
            # Unselected candidates only run in this isolated simulation, never in a live body.
            if record["binding"]["world"] != "simulation":
                return False
            if selected is None:
                return record["pin"] == pin and record["binding"]["run"] == run
            return identity(self.h.selected()["selection"]) == selected

        trace, joint = execute(
            self.bin / "weftlark-replay",
            record["binding"],
            case,
            rule if teaching is None else teaching,
            fit,
            self.plant,
            bool(self.roles),
            authorized=authorized,
        )
        self.events += len(trace["timeline"])
        trace.update(binding_id=pin, run=run, guide=teaching, home=self.samples)
        group = a.put(canonical(asdict(case)))
        row = receipt(
            a,
            context=self.ctx,
            group=group,
            run=run,
            release_id=release,
            trace=canonical(trace),
            joint=canonical(joint) if joint else None,
        )
        self.runs.append(row)
        return row, trace

    def candidate(
        self,
        label,
        tests,
        *,
        demonstration=None,
        donor=None,
        archived=None,
        relation="same",
        ancestor=None,
        resolve=None,
        wrong_fit=None,
    ):
        """Freeze tests first. Reuse the portable part only. Rehearse the target separately."""
        a, h = self.archive, self.h
        active = h.selected()
        base = identity(active["release"])
        head = identity(active["selection"])
        slots = dict(active["unit"]["portable"])
        conditions = [a.put(canonical(asdict(c))) for c in tests]
        plan = canonical(
            dict(
                holdout=conditions,
                rule="candidate passes all current and retained tasks",
                instrument=active["release"]["artifacts"]["verifier"],
            )
        )
        a.put(plan)
        # A transfer only practices a neutral home observation. No teacher offset is supplied.
        n = len(self.fit.order)
        taught = demonstration[1] if demonstration else [0] * n
        exercise = Case(
            demonstration[0] if demonstration else "home", (0,) * n, tuple(taught), 0
        )
        practice, trace = self.run(
            base, exercise, teaching=taught if demonstration else None, selected=head
        )
        require(trace["gauge"]["passed"], "practice_failed")
        fit = calibrate(self.plant.order, self.plant.signs, trace["home"])
        sources, pins = [], []
        if donor is None and archived is None:
            kind = "local"
            learned = imitate(exercise.landmark, trace["command"], fit)
            slots[exercise.slot] = a.put(canonical(learned))
        else:
            # The trusted fixture reads an approved snapshot independently of the bundle.
            if archived is None:
                pin = identity(donor.h.selected())
                contribution = donor.h.share()
            else:
                contribution, pin = archived
            origin = parse(contribution.origin)
            pins.append(pin)
            mapping = canonical(
                dict(
                    source=origin["context"]["adapter"],
                    target=self.ctx["adapter"],
                    relation=relation,
                    transform=inspect.getsource(Axes),
                )
            )
            sources.append(
                contribution.stage(a, expected=pin, relation=relation, mapping=mapping)
            )
            incoming = origin["unit"]["portable"]
            if ancestor is None:
                kind, slots = "transfer", dict(incoming)
            else:
                kind = "merge"
                branches = {head: slots, identity(origin["selection"]): incoming}
                slots = merge(ancestor["portable"], branches, resolve=resolve)
        candidate = self.publish(slots, wrong_fit or fit, base)
        how = method(
            a,
            kind,
            inspect.getsource(imitate).encode()
            + inspect.getsource(calibrate).encode()
            + inspect.getsource(merge).encode(),
            sources=sources,
            ancestor=ancestor,
            resolve=resolve,
        )
        change = h.propose(
            head,
            candidate,
            part=h.part,
            author="learner",
            method=how,
            practice=[dict(group=identity(asdict(exercise)), **practice)],
            plan=plan,
            holdout=conditions,
        )
        trials = []
        for case, group in zip(tests, conditions, strict=True):
            before, left = self.run(base, case, selected=head)
            after, right = self.run(candidate, case)
            finding = "pass" if right["gauge"]["passed"] else "fail"
            trials.append(dict(group=group, before=before, after=after, finding=finding))
            self.rows.append(
                dict(
                    subject=self.name,
                    branch=label,
                    slot=case.slot,
                    landmark=str(case.landmark),
                    before=left["verdict"],
                    after=right["verdict"],
                    error=str(right["gauge"]["residual"]),
                    finding=finding,
                )
            )
        review = h.review(
            change,
            reviewer="gauge",
            report=canonical(dict(label=label, trials=trials)),
            trials=trials,
        )
        self.reviews.append(review)
        packet = h.packet(
            "promote",
            candidate,
            previous=head,
            review=review,
            actor="owner",
            reason=label.encode(),
        )
        return packet, dict(
            origins=pins, ancestor=identity(ancestor) if ancestor is not None else None
        )

    def choose(self, *args, **kwargs):
        packet, pins = self.candidate(*args, **kwargs)
        self.accept(packet, **pins)
        return packet["selection"]["release_id"]

    def rollback(self, release):
        h = self.h
        return self.accept(
            h.packet(
                "rollback",
                release,
                previous=identity(h.history()[-1]),
                actor="owner",
                reason=b"recovery drill",
            )
        )


def expect_refusal(code, fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except Refusal as error:
        if str(error) == code:
            return
        raise
    raise AssertionError("expected " + code)


def study(out, binaries, *, approvals, git=True):
    require(isinstance(approvals, SimulatedApprovals), "simulation_only")
    out.mkdir(parents=True, exist_ok=False)
    cart1 = Learner(out, binaries, "AGV.1", "mm", Axes((0,), (1,), (4,)), approvals=approvals)
    cart2 = Learner(out, binaries, "AGV.2", "mm", Axes((0,), (1,), (-7,)), approvals=approvals)
    left = Learner(out, binaries, "left", "deg", Axes((0, 1), (1, 1), (1, -2)))
    right = Learner(out, binaries, "right", "deg", Axes((1, 0), (1, -1), (-3, 2)))

    cart1.choose("teach.gate", GATE, demonstration=("gate", [30]))
    left.choose("teach.pinch", PINCH, demonstration=("pinch", [25, -14]))
    for target, donor, tests, relation in [
        (cart2, cart1, GATE, "same"),
        (right, left, PINCH, "mirror"),
    ]:
        first = target.h.history()
        raw, pins = target.candidate(
            "native.copy", tests, donor=donor, relation=relation, wrong_fit=donor.fit
        )
        expect_refusal("regression", target.h.append, raw, **pins)
        require(target.h.history() == first, "rejected_change_selected")
        target.choose("calibrated." + relation, tests, donor=donor, relation=relation)

    origin = identity(cart1.h.selected()["selection"])
    cart1.choose("revise.gate", GATE, demonstration=("gate", [31]))
    cart2.choose("teach.bay", GATE + BAY, demonstration=("bay", [14]))
    old = cart2.h.selected()
    head = identity(old["selection"])
    histories = [cart1.h, cart2.h]
    fork = common_base(histories, [head, identity(cart1.h.selected()["selection"])])
    require(fork["selection"] == origin, "wrong_first_fork")
    update, pins = cart2.candidate("combine", GATE + BAY, donor=cart1, ancestor=fork)
    cart2.accept(update, **pins)
    require(set(cart2.h.selected()["unit"]["portable"]) == {"gate", "bay"}, "lost_skill")
    require(head != identity(cart2.h.selected()["selection"]), "missing_successor")
    expect_refusal("stale_selection", cart2.h.append, update, **pins)

    # Two different edits to the now shared gate rule. Neither wins by arrival time.
    revised = identity(cart1.h.selected()["selection"])
    cart1.choose("tune.gate.one", GATE, demonstration=("gate", [29]))
    local = cart2.choose("tune.gate.two", GATE + BAY, demonstration=("gate", [32]))
    other = identity(cart1.h.selected()["selection"])
    own = identity(cart2.h.selected()["selection"])
    common = common_base(histories, [other, own])
    require(common["selection"] == revised, "wrong_second_fork")
    branches = {
        other: cart1.h.selected()["unit"]["portable"],
        own: cart2.h.selected()["unit"]["portable"],
    }
    try:
        merge(common["portable"], branches)
    except Conflict as e:
        require(set(e.choices) == {"gate"}, "wrong_conflict")
        (out / "conflict.json").write_bytes(canonical(e.choices))
    else:
        raise AssertionError("a divergent entry was silently combined")
    merged = cart2.choose(
        "resolve.gate", GATE + BAY, donor=cart1, ancestor=common, resolve={"gate": other}
    )
    require(
        cart2.h.get(cart2.h.selected()["unit"]["portable"]["gate"]) == [29], "wrong_resolution"
    )

    # B now teaches A the bay skill. A retains its own adapter and calibration.
    cart1.choose("peer.bay", GATE + BAY, donor=cart2)
    group = Learner(
        out,
        binaries,
        "fleet",
        "tick",
        Axes((0,), (1,), (0,)),
        roles={"first": cart1, "second": cart2},
        approvals=approvals,
    )
    group.choose("stagger", CROSS, demonstration=("cross", [2]))
    membership = group.h.selected()["context"]
    archive = (group.h.share(), identity(group.h.selected()))
    cart2.rollback(local)
    expect_refusal("wrong_context", group.h.selected)
    cart2.rollback(merged)
    require(merged == cart2.h.selected()["selection"]["release_id"], "wrong_return")
    require(membership != group.snapshot(), "stale_role_pins")
    expect_refusal("wrong_context", group.h.selected)
    require(
        cart1.h.selected()["selection"] == membership["members"][0]["selection"],
        "other_member_changed",
    )

    # The original context stays retired. A new group must compare the old
    # portable schedule with its own baseline on new cases.
    renewed = Learner(
        out, binaries, "fleet", "tick", group.plant, roles=group.roles, approvals=approvals
    )
    renewed.choose(
        "requalify", [Case("cross", (x,), (2,), 1) for x in (5, 8, 12)], archived=archive
    )
    require(
        renewed.h.selected()["unit"]["portable"]
        == parse(archive[0].origin)["unit"]["portable"],
        "wrong_reused_table",
    )
    subjects = {
        "AGV.1": cart1,
        "AGV.2": cart2,
        "left": left,
        "right": right,
        "fleet": group,
        "fleet.recheck": renewed,
    }
    people = list(subjects.values())
    rows = [row for body in people for row in body.rows]
    with (out / "pairs.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    runs = [r["run"] for body in people for r in body.runs]
    require(len(set(runs)) == len(runs), "run_reused")
    summary = dict(
        pairs=len(rows),
        runs=len(runs),
        events=sum(p.events for p in people),
        simulated_approvals=approvals.ledger,
        rejected_pairs=sum(r["finding"] == "fail" for r in rows),
        choices={k: len(p.h.history()) for k, p in subjects.items()},
        reviews={k: p.reviews for k, p in subjects.items()},
        contexts={k: p.ctx for k, p in subjects.items()},
        stale_group_after_rollback=True,
        stale_group_after_return=True,
    )
    if git:
        summary["refs"] = export_git([(p.h, p.reviews) for p in people], out / "skills.git")
    (out / "summary.json").write_bytes(canonical(summary))
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="a new directory")
    parser.add_argument("--bin", type=Path, default=default_adapter().parent)
    parser.add_argument(
        "--no-git", action="store_true", help="omit the optional local bare view"
    )
    parser.add_argument(
        "--simulate-approvals",
        action="store_true",
        required=True,
        help="exercise acceptance with simulation-only identities",
    )
    args = parser.parse_args()
    result = study(args.output, args.bin, approvals=SimulatedApprovals(), git=not args.no_git)
    print({k: result[k] for k in ["pairs", "runs", "events", "rejected_pairs", "choices"]})


if __name__ == "__main__":
    main()
