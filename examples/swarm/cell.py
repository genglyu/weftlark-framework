"""Six scoped Rust alignment fixtures, three cooperative checks and a separate job outcome."""

from dataclasses import asdict, replace

from examples.collective_bench import Axes, Case, config, execute
from weftlark.mission import Book, Finding, Mission, Part, Survey

MS = 1_000_000
ZERO = {"A.base": 4, "B.base": -7, "C.base": 5, "C.arm": -3, "D.base": 2, "E.base": 1}
PAIRS = (
    ("feed", "A.base", "B.base"),
    ("inspect", "C.base", "C.arm"),
    ("return", "D.base", "E.base"),
)


def lineup(run="baseline"):
    def role(lane):
        return Part(
            lane,
            lane[0],
            f"offset.30.zero.{ZERO[lane]}",
            "aligned.2",
            f"gauge.{lane}",
            lane=lane,
        )

    children = tuple(
        Part(
            name,
            f"group.{name}",
            f"{name}.1",
            "mutual.2",
            f"station.{name}",
            children=(role(first), role(second)),
        )
        for name, first, second in PAIRS
    )
    root = Part("line", "fleet", "shift.1", "lot.1", "quality", children=children)
    return Mission(
        run,
        "lot.7",
        "cell.clock",
        1,
        "floor.4",
        "tree.1",
        0,
        80 * MS,
        "site",
        root,
        ("exchange", "inspection", "checkout"),
    )


def survey(r, now):
    return Survey(r.pin, r.mission.owner, now, now, r.lanes, r.resources, True)


def alignment(binary, r, name, scenario, qualified):
    # Scope tokens are short local handles. The manifest retains the full mission pin.
    lane = r.parts[name].lane
    ctx = "m." + r.pin[:26]
    run = f"{r.mission.run}.{lane}"
    binding = dict(run=run, configure=config(lane, ctx, "mm", 1))
    known = ZERO[lane]
    drift = {"A.base": -2, "B.base": 2}.get(lane, 0) if scenario == "pair_offset" else 0
    if scenario == "bad_fit" and lane == "E.base":
        drift = 8
    fit = Axes((0,), (1,), (known,))
    plant = replace(fit, zero=(known + drift,))
    trace, _ = execute(
        binary,
        binding,
        Case("port", (50,), (30,), 2),
        (30,),
        fit,
        plant,
        False,
        authorized=qualified,
    )
    return dict(pin=r.pin, binding=binding, lane=lane, drift_mm=drift, **trace)


def exercise(binary, scenario, write):
    if scenario not in OUTCOMES:
        raise ValueError("unknown scenario")
    task = lineup(scenario)
    # External simulation fixture. A set change models a withdrawal, not real authorization.
    simulated = {task.pin}
    book = Book(task.owner, task.clock, lambda v: v.pin in simulated)
    r = book.reserve(task, 0)
    observations = {}
    now = 0
    reason = ""
    lots = None if scenario == "lost_joint" else (7, 7, 8 if scenario == "wrong_lot" else 7)
    stowed = None if scenario == "missing_stow" else True

    def record(name, result):
        node = r.parts[name]
        book.record(r, Finding(r.pin, name, node.assessor, now, now, result), now)

    # Arm and chassis here only exercise independent terminal alignment fixtures.
    # Every request uses the fixed industrial tree and an unmodified native gate.
    for lane in ZERO:
        if scenario == "revoked" and lane == "C.arm":
            simulated.clear()
        if not book.current(r, now):
            reason = "approval_withdrawn"
            break
        checks = iter((now, now + 3 * MS))
        trace = alignment(
            binary, r, lane, scenario, lambda checks=checks: book.current(r, next(checks))
        )
        trace["offset_ns"] = now
        write(trace)
        now += 7 * MS
        observations[lane] = trace["gauge"]["actual"][0]
        record(lane, "pass" if trace["verdict"] == "success" else "fail")
        if r.retired is not None:
            reason = "lane_failed"
            break
    for name, a, b in PAIRS:
        if r.retired is not None:
            break
        now += MS
        if stowed is not True and name == "inspect":
            reason = "no_stow"
            break
        # Independent station criterion. Opposite 2 mm errors can span 4 mm.
        delta = abs(observations[a] - observations[b])
        record(name, "pass" if delta <= 2 else "fail")
        if delta > 2:
            reason = "pair_span"
    if not reason:
        now += MS
        if lots is None:
            reason = "lot_evidence_missing"
        else:
            # The separately observed lot must be the same at all three stations.
            record("line", "pass" if set(lots) == {7} else "fail")
            if len(set(lots)) > 1:
                reason = "lot_mismatch"
    book.retire(r, now)
    if scenario in ("nominal", "wrong_lot"):
        book.release(r, survey(r, now + MS), now + MS)
    elif scenario == "no_clearance":
        reason = "site_missing"
    return dict(
        case=scenario,
        mission=asdict(task),
        pin=r.pin,
        alignment=observations,
        observed_lots=lots if "line" in r.findings else None,
        observed_stow=stowed if "inspect" in r.findings else None,
        grades={k: r.outcome(k) for k in r.parts},
        findings=[asdict(f) for f in r.findings.values()],
        result=r.outcome(),
        retired=r.retired,
        released=r.cleared,
        reason=reason,
        held=sorted(k for k in r.resources if book.owner_of(k) is not None),
    )


OUTCOMES = {
    "nominal": ("pass", False),
    "pair_offset": ("fail", True),
    "missing_stow": ("unknown", True),
    "bad_fit": ("fail", True),
    "revoked": ("unknown", True),
    "lost_joint": ("unknown", True),
    "wrong_lot": ("fail", False),
    "no_clearance": ("pass", True),
}
