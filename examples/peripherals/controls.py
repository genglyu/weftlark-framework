"""Fault injection at the simulated bus boundary, never inside the application."""

from dataclasses import asdict, replace

from examples.catch import bench
from weftlark.lock import canonical, require

from .hardware import ARRAY, DEPTH, SWITCH, UNKNOWN, Module, Plant
from .host import Host

G = Module(SWITCH, 11)
A = Module(ARRAY, 71)
D = Module(DEPTH, 39)
U = Module(UNKNOWN, 44)
DIRECT = (G, D)
BOTH = (A, D, G)
SCENE = bench.Scene()


def observation(host):
    c = host.scan()
    result = c.resolve()
    record = dict(snapshot=host.archive.put(c.packet), result=result, ignored=host.ignored)
    try:
        host.bind(c)
    except ValueError as e:
        record["refusal"] = str(e)
    else:
        record["refusal"] = None
    record["writes"] = len(host.plant.writes)
    return record


def admission(archive, release):
    cases = {
        "empty": (),
        "trigger_only": (G,),
        "array_only": (A,),
        "depth_only": (D,),
        "unsupported": (U, D),
        "bad_firmware": (replace(G, firmware=8), D),
        "backwards": (replace(G, reverse=True), D),
        "misaligned": (replace(G, shift_mm=1), D),
        "bad_depth": (G, replace(D, reverse=True)),
        "missing_lane": (replace(A, omit=1), D),
        "aliased_serial": (G, replace(A, serial=G.serial), D),
        "tie": (G, replace(G, serial=13), D),
        "tie_depth": (G, D, replace(D, serial=14)),
        "slow": (replace(G, period_us=4000), D),
        "inconsistent_clock": (replace(A, period_us=1000), D),
        "sensor_delay": DIRECT,
        "busy": DIRECT,
        "unselected": DIRECT,
        "budget": DIRECT,
        "horizon": DIRECT,
        "just_enough": DIRECT,
        "wrong_material": DIRECT,
        "converted_only": (D, A),
        "fastest": BOTH,
        "unknown_extra": (U, G, D),
        "reordered": (D, G, U),
        "failed_fast_path": (A, D, replace(G, reverse=True)),
    }
    rows = {}
    for name, parts in cases.items():
        plant = Plant(SCENE, parts)
        host = Host(plant, archive, release)
        if name == "busy":
            host.busy.add("jaw.right")
        if name == "unselected":
            host.current = None
        if name == "budget":
            host.budget = 5
        if name in ("horizon", "just_enough"):
            host.end_ns = 570_000 + int(name == "just_enough")
        if name == "wrong_material":
            plant.model.geom("white").rgba[:3] = 0.1
        if name == "sensor_delay":
            plant.model.sensor_delay[0] = 0.001
        rows[name] = observation(host) | dict(modules=[asdict(m) for m in parts])
    return rows


def register_sequence(archive, release):
    # No recompile, no application restart and no motion between changes.
    # The devices already exist in MJCF. Connect/disconnect their bus rows.
    plant = Plant(SCENE, BOTH)
    host = Host(plant, archive, release)
    model, data = plant.model, plant.data
    rows = plant.model.sensor_user
    original = rows[:, 1].copy()
    phases = ((), (G,), (G, D), (G, D, A), (D, A), (A,), (D, A))
    records = []
    for epoch, modules in enumerate(phases, start=1):
        plant.epoch = epoch
        active = {m.serial for m in modules}
        rows[:, 1] = [n if n in active else 0 for n in original]
        records.append(dict(active=sorted(active)) | observation(host))
        require(plant.model is model and plant.data is data and data.time == 0, "changed_bench")
    # Run the exact catalog just observed, with a fresh check at claim.
    program = host.bind(host.scan())
    row = bench.episode(
        lambda _: plant, plant.binding, SCENE, program, "docked", release=release
    )
    require(plant.model is model and plant.data is data, "rebuilt_bench")
    return records, dict(
        row=row,
        rechecked=plant.binding.rechecked,
        telemetry=archive.put(canonical(dict(reads=plant.reads, writes=plant.writes))),
    )


def interruption(archive, release, phase, seq, fault):
    plant = Plant(SCENE, BOTH)
    host = Host(plant, archive, release)
    if fault == "expiry":
        host.end_ns = seq * 1_000_000 + 570_000
    catalog = host.scan()
    program = host.bind(catalog)
    original = plant.model.sensor_user.copy()

    def inject(robot, n):
        if n != seq:
            return
        if fault in ("gate", "witness"):
            robot.disconnect(G.serial if fault == "gate" else D.serial)
        elif fault == "epoch":
            robot.epoch += 1
        elif fault == "selection":
            host.current = None
        elif fault == "reservation":
            host.busy.add("jaw.right")
        elif fault == "precommit":
            host.busy.add("jaw.right")
            return  # only the runtime's final check can catch this change
        else:
            raise ValueError("bad_fault")
        robot.ports()

    if fault != "expiry":
        setattr(plant, phase, inject)
    name = f"loss.{phase}.{seq}.{fault}"
    try:
        bench.episode(lambda _: plant, plant.binding, SCENE, program, name, release=release)
    except ValueError as e:
        cause = str(e)
    else:
        raise AssertionError("continued after loss")
    run = plant.engine.run
    # A complete alternative may exist. It is advice for a new run only.
    after = host.scan()
    plant.model.sensor_user[:] = original
    plant.epoch += 1
    host.current = host.selection
    host.busy.clear()
    try:
        plant.ports()
    except ValueError as e:
        denied = str(e)
    else:
        raise AssertionError("revived old ports")
    try:
        run.step(run.index, bench.PERIOD)
    except RuntimeError as e:
        retry = str(e)
    else:
        raise AssertionError("revived old grant")
    return dict(
        phase=phase,
        seq=seq,
        fault=fault,
        cause=cause,
        pin=run.pin,
        rechecked=plant.binding.rechecked,
        old_ports=denied,
        retry=retry,
        dispatched=run.dispatched,
        receipts=run.receipts,
        uncertain=run.uncertain,
        status=run.status,
        writes=plant.writes,
        events=plant.events,
        losses=plant.losses,
        remaining=archive.put(after.packet),
        advice=after.resolve(),
    )


class Occluded(Plant):
    """Counterfactual missing returns at selected sensor addresses after calibration."""

    def mask(self, serial, channels):
        self.masked = [
            int(self.model.sensor_adr[i])
            for i, registers in enumerate(self.model.sensor_user)
            if registers[1] == serial and registers[2] in channels
        ]
        require(self.masked, "no_test_channel")
        self.changed = 0

    def advance(self, index):
        for address in self.masked:
            if self.data.sensordata[address] != -1:
                self.changed += 1
            self.data.sensordata[address] = -1
        super().advance(index)


def counterfactuals(archive, release):
    records = {}
    for name, parts, device, channels in [
        ("switch", DIRECT, G, [0]),
        ("centre", (A, D), A, [1]),
        ("unused", BOTH, A, [1]),
        ("witness", (A, D), D, [0]),
    ]:
        plant = Occluded(SCENE, parts)
        plant.mask(device.serial, channels)
        host = Host(plant, archive, release)
        program = host.bind(host.scan())
        row = bench.episode(
            lambda _, device=plant: device,
            plant.binding,
            SCENE,
            program,
            "mask." + name,
            release=release,
        )
        records[name] = dict(
            row=row,
            addresses=plant.masked,
            rechecked=plant.binding.rechecked,
            changed=plant.changed,
            telemetry=archive.put(canonical(dict(reads=plant.reads, writes=plant.writes))),
        )
    return records


def recover(archive, release):
    # Fresh scene, generation of the simulated bus, handles, lock and grant.
    plant = Plant(SCENE, (D, A))
    plant.epoch = 2
    host = Host(plant, archive, release)
    program = host.bind(host.scan())
    row = bench.episode(
        lambda _: plant, plant.binding, SCENE, program, "recovered", release=release
    )
    return dict(
        row=row,
        rechecked=plant.binding.rechecked,
        telemetry=archive.put(canonical(dict(reads=plant.reads, writes=plant.writes))),
    )


def run(archive, release):
    drops = [
        interruption(archive, release, phase, seq, "gate")
        for phase, indices in (("after_receipt", range(1, 5)), ("before_write", range(1, 6)))
        for seq in indices
    ]
    drops.extend(
        interruption(archive, release, "after_receipt", 2, fault)
        for fault in ("witness", "epoch", "selection", "reservation")
    )
    drops.append(interruption(archive, release, "after_proposal", 3, "precommit"))
    drops.extend(interruption(archive, release, "tick", ms, "expiry") for ms in (100, 176))
    sequence, docked = register_sequence(archive, release)
    return dict(
        admission=admission(archive, release),
        registration=sequence,
        docked=docked,
        drops=drops,
        recovery=recover(archive, release),
        masks=counterfactuals(archive, release),
    )
