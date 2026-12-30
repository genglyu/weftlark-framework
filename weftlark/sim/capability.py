"""Trusted host integration for Capability 1 and Lock 1 in synchronous simulations.

Probe local drivers, consult a separate host review and pass opaque callbacks
to Rust. The inventory contains descriptions only. Never import a module,
load a device driver or evaluate code named by a peripheral.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from weftlark.lock import Archive, Refusal, canonical, parse, require


@dataclass(frozen=True)
class Endpoint:
    """One trusted local registration. connect builds a passive endpoint.

    live must attest the exact currently installed content, working domain,
    selection and any required ownership. A missing or unknown fact vetoes use.
    """

    name: str
    offer: dict
    connect: Callable[[dict], object]
    live: Callable[[], bool]


class Catalog:
    """Collect a finite snapshot. Each probe can emit zero or more endpoints."""

    def __init__(
        self,
        scope,
        goal,
        probes: Iterable[Callable[[], Iterable[Endpoint]]],
        review: Callable[[str, dict], dict | None],
        *,
        at_ns,
        busy,
        budget,
    ):
        entries, offers, checks = {}, {}, {}
        for probe in probes:
            for entry in probe():
                key = entry.name
                require(key not in entries, "duplicate_provider")
                entries[key] = entry
                offers[key] = parse(canonical(entry.offer))
                proof = review(key, parse(canonical(offers[key])))
                if proof is not None:
                    checks[key] = proof
        self._entries = MappingProxyType(entries)
        self.packet = canonical(
            dict(
                capability="1",
                scope=scope,
                goal=goal,
                at_ns=str(at_ns),
                offers=offers,
                checks=checks,
                busy=sorted(busy),
                budget=budget,
            )
        )

    def resolve(self):
        """Inspect the Rust result even for an unavailable or ambiguous request."""
        from _weftlark import resolve_capability

        return parse(resolve_capability(self.packet))


class BoundArchive(Archive):
    """One simulation binding. Re-enumerate at claim, then latch any loss.

    Driver probes and review callbacks are trusted platform code. The same
    content store must contain the schema, installation, calibration, context,
    selection (when present) and evidence bytes named by the selected plan.
    """

    def __init__(
        self,
        archive: Archive,
        catalog: Catalog,
        rescan: Callable[[], Catalog],
        read_epoch: Callable[[], int],
    ):
        from _weftlark import CapabilityPlan

        super().__init__(archive.root)
        self._resolver = CapabilityPlan(catalog.packet)
        self._scan = rescan
        self._epoch = read_epoch
        self._snapshot = self.put(catalog.packet)
        self._identity = bytes.fromhex(self._resolver.identity)
        self._pin = self._guard = self._ports = None
        self._retired = False
        self._checks = ()
        self.rechecked = None

    @property
    def plan(self):
        return parse(self._resolver.record)

    @property
    def plan_id(self):
        return self._resolver.identity

    def _artifacts(self, artifacts):
        snapshot = parse(self.read(self._snapshot))
        self.read(snapshot["scope"]["context"])
        for step in self.plan["steps"]:
            k = step["provider"]
            row, proof = snapshot["offers"][k], snapshot["checks"][k]
            for ref in (
                row["implementation"],
                row["calibration"],
                row["port"]["schema"],
                row["selection"],
                proof["evidence"],
            ):
                if ref is not None:
                    self.read(ref)
        manifest = dict(
            capability="1",
            base=self.put(artifacts["adapter"]),
            host=self.put(Path(__file__).read_bytes()),
            snapshot=self._snapshot,
            plan=self.plan,
            plan_id=self.plan_id,
        )
        return artifacts | {"adapter": canonical(manifest)}

    def prepare(self, release_id, config, environment, *, world, run):
        require(world == "simulation", "wrong_world")
        require(self._pin is None, "binding_already_prepared")
        scope = parse(self.read(self._snapshot))["scope"]
        require(scope["clock"] == config["clock"], "wrong_clock")
        self._pin = super().prepare(
            release_id, config, self._artifacts(environment), world=world, run=run
        )
        return self._pin

    def claim_simulation(self, pin, artifacts):
        from _weftlark import CapabilityPlan

        require(pin == self._pin and pin is not None, "wrong_binding")
        require(self._guard is None and not self._retired, "run_already_used")
        fresh = self._scan()
        resolved = CapabilityPlan(fresh.packet)
        require(resolved.identity == self.plan_id, "plan_changed")
        self.rechecked = self.put(fresh.packet)
        snapshot = parse(fresh.packet)
        now = int(snapshot["at_ns"])
        require(now >= int(parse(self.read(self._snapshot))["at_ns"]), "dependency_clock")
        entries = fresh._entries
        selected = tuple(sorted({s["provider"] for s in self.plan["steps"]}))
        for k in selected:
            require(
                canonical(entries[k].offer) == canonical(snapshot["offers"][k]),
                "registration_changed",
            )
        self._checks = tuple(entries[k].live for k in selected)
        require(all(check() is True for check in self._checks), "dependency_missing")
        stored = self._artifacts(artifacts)
        self.inspect(pin, stored)
        # No driver receives a writer during assembly. Bind to the freshly
        # enumerated handles, never stale callbacks captured on the first scan.
        ports = resolved.assemble(lambda key, slots: entries[key].connect(slots))
        guard = resolved.watch(bytes.fromhex(pin))
        epoch = self._epoch()
        require(type(epoch) is int, "dependency_clock")
        guard.check(
            now,
            bytes.fromhex(pin),
            self._identity,
            epoch,
            all(check() is True for check in self._checks),
        )
        record = super().claim_simulation(pin, stored)
        self._guard, self._ports = guard, ports
        return record

    def check_dependencies(self, run):
        """Run calls this even on silent ticks and immediately before commit."""
        self.use(run, run.now)

    def use(self, run, now_ns):
        """Check at use, on idle ticks and at the writer. Do not retain the result."""
        try:
            if (
                self._retired
                or self._guard is None
                or run.fault is not None
                or run.status[0] == "closed"
            ):
                raise Refusal("binding_inactive")
            healthy = all(check() is True for check in self._checks)
            epoch = self._epoch()
            require(type(epoch) is int and type(now_ns) is int, "dependency_clock")
            self._guard.check(now_ns, bytes.fromhex(run.pin), self._identity, epoch, healthy)
            return self._ports
        except Exception as exc:
            self._retired = True
            run.cancel(str(exc))
            raise
