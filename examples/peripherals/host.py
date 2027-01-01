"""Local host for a fixed optical.catch request. No per-device application branches."""

from pathlib import Path

from examples.catch import bench, judge, policy
from weftlark.lock import canonical, digest, parse, require
from weftlark.sim.capability import BoundArchive, Catalog, Endpoint

from . import drivers, hardware, matrix, qualification

PORT_FIELDS = ("interface", "revision", "frame", "unit", "mode", "result", "on_loss")
HEIGHT = {"height": ["mm", 205, 205]}
DEPTH = {"depth": ["um", 29000, 34000]}
TRAVEL = {
    "left": ["um", -72000, -29000],
    "right": ["um", 29000, 72000],
    "step": ["um", 0, 8600],
}
LIFETIME_NS = 500_000_000


def content(obj):
    return digest(canonical(obj))


def contracts(archive):
    schemas = parse((matrix.BASE / "protocol/profiles/runtime/capability-v1-optical-ports.json").read_bytes())["ports"]
    config = bench.configuration()
    proof = schemas["catch"]["assessment"]
    require(
        schemas["pair"]["channels"] == config["axes"]
        and schemas["pair"]["atomic"] is True
        and schemas["catch"]["result"] == config["criterion"]
        and all(
            p["tick_ns"] == config["tick_ns"] and p["clock"] == config["clock"]
            for p in schemas.values()
        )
        and proof["start_ns"] == str(judge.START)
        and proof["end_ns"] == str(judge.END)
        and proof["depth_um"] == DEPTH["depth"][1:]
        and proof["final_ns"] == str(bench.STEPS * policy.STEP)
        and schemas["array"]["channels"][1] == schemas["centre"]["channels"][0],
        "incompatible_port_files",
    )
    return schemas, {
        key: {name: spec[name] for name in PORT_FIELDS}
        | {"schema": archive.put(canonical(spec))}
        for key, spec in schemas.items()
    }


class Host:
    def __init__(self, plant, archive, release):
        self.plant, self.archive = plant, archive
        self.schemas, self.ports = contracts(archive)
        self.release = release
        self.memory = parse(archive.read(release))["artifacts"]["memory"]
        self.selection = self.store(
            dict(
                world="simulation",
                subject="bench.catcher",
                purpose="isolated.replay",
                release=release,
                memory=self.memory,
            )
        )
        self.current = self.selection
        self.source = self.store(
            {
                name: archive.put(Path(module).read_bytes())
                for name, module in (
                    ("host", __file__),
                    ("bus", hardware.__file__),
                    ("drivers", drivers.__file__),
                    ("review", qualification.__file__),
                )
            }
        )
        self.context = self.store(
            dict(
                source=self.source,
                world="simulation",
                clock="fixed",
                fixture="white.sphere.40mm.only",
                carrier="kinematic.ledges",
                step_ns=policy.STEP,
                delays="declared.serial.simulation.model",
                acceptance="lower.range.40ms.3",
            )
        )
        self.pair_calibration = self.store(bench.configuration()["axes"])
        self.end_ns = LIFETIME_NS
        self.busy = set()
        self.budget = 128
        self.ignored = []
        self.observed = []
        self.disabled = set()
        self.goal = self.need("catch", ["behavior"], within=1_500_000)

    def store(self, value):
        return self.archive.put(canonical(value))

    def need(self, port, kinds, limits=None, *, within=1_000_000):
        return dict(
            port=self.ports[port],
            kinds=kinds,
            period_ns=str(policy.STEP),
            within_ns=str(within),
            limits=limits or {},
        )

    def register(
        self,
        key,
        kind,
        port,
        cost,
        connect,
        *,
        inputs=None,
        rated=None,
        resources=(),
        calibration=None,
        implementation=None,
        period=policy.STEP,
        live=lambda: True,
    ):
        selection = self.selection if kind == "memory" else None
        offer = dict(
            kind=kind,
            port=self.ports[port],
            entry="bench." + port,
            implementation=implementation or self.source,
            selection=selection,
            calibration=calibration,
            period_ns=str(period),
            delay_ns=str(cost),
            rated=rated or {},
            resources=sorted(resources),
            requires=inputs or {},
        )

        def healthy():
            return (
                key not in self.disabled
                and live()
                and self.busy.isdisjoint(resources)
                and (selection is None or self.current == selection)
            )

        return Endpoint(key, offer, connect, healthy)

    def builtins(self):
        # One unchanged contract. Neither the requested task nor these
        # dependency slots mention a bus address, product or route.
        inputs = self.schemas["catch"]["requires"]
        yield self.register(
            "optical.catch",
            "behavior",
            "catch",
            80_000,
            dict,
            implementation=self.release,
            live=lambda: qualification.fixture_ok(self.plant.model),
            inputs={
                "trigger": self.need(
                    inputs["trigger"], ["adapter", "sensor"], HEIGHT, within=600_000
                ),
                "depth": self.need(inputs["depth"], ["sensor"], DEPTH, within=300_000),
                "actuator": self.need(inputs["actuator"], ["actuator"], TRAVEL, within=300_000),
                "learned": self.need(inputs["learned"], ["memory"], within=0),
            },
        )
        yield self.register(
            "local.program",
            "memory",
            "memory",
            0,
            lambda slots: policy.Program(**parse(self.archive.read(self.memory))),
            implementation=self.memory,
        )
        yield self.register(
            "jaw.pair",
            "actuator",
            "pair",
            200_000,
            lambda slots: self.plant.write_pair,
            resources=["jaw.left", "jaw.right"],
            calibration=self.pair_calibration,
            rated=TRAVEL,
        )
        yield self.register(
            "select.centre",
            "adapter",
            "centre",
            40_000,
            drivers.project,
            inputs={"bundle": self.need("array", ["sensor"], HEIGHT)},
            rated=HEIGHT,
        )
        yield self.register(
            "range.to.gate",
            "adapter",
            "trigger",
            60_000,
            drivers.gate,
            inputs={"distance": self.need("centre", ["adapter", "sensor"], HEIGHT)},
            rated=HEIGHT,
        )

    def devices(self):
        for d in self.observed:
            profile = d.driver
            yield self.register(
                d.name,
                "sensor",
                profile.output,
                profile.delay_ns,
                d.connect,
                rated=profile.rated,
                period=d.period,
                live=d.live,
                calibration=self.store(d.calibration()),
            )

    def scan(self):
        self.observed, self.ignored = drivers.scan(self.plant)
        scope = dict(
            world="simulation",
            host="bench",
            epoch=self.plant.epoch,
            context=self.context,
            clock="fixed",
        )
        by_id = {d.name: d for d in self.observed}

        def review(name, offer):
            # Host-owned qualification and selection. The profiles and
            # software budgets are trusted lab inputs, not measured WCETs.
            if name in by_id:
                device = by_id[name]
                ok, available, facts = qualification.commission(
                    device, self.schemas[device.driver.output]
                )
            else:
                available = {
                    "jaw.pair": TRAVEL,
                    "select.centre": HEIGHT,
                    "range.to.gate": HEIGHT,
                }.get(name, {})
                ok = bool(qualification.fixture_ok(self.plant.model))
                facts = dict(profile="fixed.bench", fixture_ok=ok, software=self.source)
            evidence = self.store(
                dict(provider=name, host=scope, facts=facts, available=available)
            )
            return dict(
                scope=content(scope),
                offer=content(dict(id=name, offer=offer)),
                status="pass" if ok and name not in self.disabled else "fail",
                evidence=evidence,
                available=available,
                from_ns="0",
                until_ns=str(self.end_ns),
                selection=self.current if name == "local.program" else None,
            )

        return Catalog(
            scope,
            self.goal,
            [self.builtins, self.devices],
            review,
            at_ns=self.plant.now,
            busy=self.busy,
            budget=self.budget,
        )

    def bind(self, catalog):
        self.plant.binding = binding = BoundArchive(
            self.archive, catalog, self.scan, lambda: self.plant.epoch
        )
        snapshot = parse(catalog.packet)
        (memory,) = [
            snapshot["offers"][s["provider"]]
            for s in binding.plan["steps"]
            if snapshot["offers"][s["provider"]]["kind"] == "memory"
        ]
        require(memory["implementation"] == self.memory, "memory_mismatch")
        program = policy.Program(**parse(binding.read(memory["implementation"])))
        require(program.ray_mm == HEIGHT["height"][1], "incompatible_program")
        return program
