"""The optional simulation host must revalidate installed handles and all bytes."""

import tempfile
import unittest
from types import SimpleNamespace

from examples.catch import bench, search
from tests.native.capability import fixture, link
from weftlark.lock import Archive, Refusal, canonical, parse
from weftlark.sim.capability import BoundArchive, Catalog, Endpoint


class Discovery(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.archive = a = Archive(temp.name)
        self.c = bench.configuration()
        self.b = bench.behavior(search.BASE)
        self.release = a.publish(self.c, self.b)
        self.env = {
            k: k.encode()
            for k in ("adapter", "runtime", "plant", "transport", "calibration", "scenario")
        }
        d = self.d = fixture()
        d["scope"].update(clock=self.c["clock"], context=a.put(b"assigned workcell"))
        for n, offer in d["offers"].items():
            offer["implementation"] = a.put(n.encode())
            for k in ("calibration", "selection"):
                if offer[k] is not None:
                    offer[k] = a.put((n + "." + k).encode())
            proof = d["checks"][n]
            proof.update(selection=offer["selection"], evidence=a.put(("proof." + n).encode()))
        for need in [
            d["goal"],
            *d["offers"].values(),
            *(r for v in d["offers"].values() for r in v["requires"].values()),
        ]:
            p = need["port"]
            p["schema"] = a.put(p["interface"].encode())
        link(d)
        self.tag = "first"
        self.live = True
        self.registrations = []

    def scan(self):
        d = self.d

        def probe():
            tag = self.tag
            for n, offer in d["offers"].items():

                def connect(inputs, n=n):
                    self.registrations.append((tag, n))
                    return n, inputs

                yield Endpoint(n, offer, connect, lambda: self.live)

        return Catalog(
            d["scope"],
            d["goal"],
            [probe],
            lambda n, o: d["checks"].get(n),
            at_ns=100,
            busy=d["busy"],
            budget=60,
        )

    def stage(self):
        w = BoundArchive(self.archive, self.scan(), self.scan, lambda: 2)
        pin = w.prepare(self.release, self.c, self.env, world="simulation", run="a")
        self.tag = "fresh"
        return w, pin

    def test_rescan_and_latched_retirement(self):
        w, pin = self.stage()
        result = w.claim_simulation(pin, self.env | self.b)
        adapter = parse(w.read(result["installed"]["adapter"]))
        self.assertEqual(adapter["plan_id"], w.plan_id)
        self.assertEqual(adapter["plan"], w.plan)
        self.assertEqual(len(self.registrations), 5)
        self.assertTrue(all(tag == "fresh" for tag, n in self.registrations))
        with self.assertRaisesRegex(Refusal, "run_already_used"):
            w.claim_simulation(pin, self.env | self.b)
        errors = []
        run = SimpleNamespace(pin=pin, status=("running",), fault=None, cancel=errors.append)
        root = w.use(run, 100)
        self.assertEqual(root[1]["eyes"][1]["ray"], ("beam", {}))
        self.live = False
        with self.assertRaisesRegex(ValueError, "dependency_missing"):
            w.use(run, 101)
        self.live = True
        with self.assertRaisesRegex(Refusal, "binding_inactive"):
            w.use(run, 102)
        self.assertEqual(errors, ["dependency_missing", "binding_inactive"])

    def test_approved_replacement_still_requires_new_binding(self):
        w, pin = self.stage()
        self.d["offers"]["beam"]["implementation"] = w.put(b"approved different firmware")
        link(self.d)
        with self.assertRaisesRegex(Refusal, "plan_changed"):
            w.claim_simulation(pin, self.env | self.b)
        self.assertFalse(self.registrations)

    def test_revoke_before_claim(self):
        w, pin = self.stage()
        self.d["busy"].append("hand.right")
        with self.assertRaisesRegex(ValueError, "unavailable"):
            w.claim_simulation(pin, self.env | self.b)
        self.assertFalse(self.registrations)

    def test_epoch_change_between_probing_and_activation(self):
        w = BoundArchive(self.archive, self.scan(), self.scan, lambda: 3)
        pin = w.prepare(self.release, self.c, self.env, world="simulation", run="a")
        with self.assertRaisesRegex(ValueError, "dependency_replaced"):
            w.claim_simulation(pin, self.env | self.b)
        self.assertFalse(list(w.root.glob("used-*")))

    def test_handle_descriptor_mutated_after_scan(self):
        def stale():
            catalog = self.scan()
            self.d["offers"]["beam"]["entry"] = "unexpected"
            return catalog

        w = BoundArchive(self.archive, self.scan(), stale, lambda: 2)
        pin = w.prepare(self.release, self.c, self.env, world="simulation", run="a")
        with self.assertRaisesRegex(Refusal, "registration_changed"):
            w.claim_simulation(pin, self.env | self.b)
        self.assertFalse(self.registrations)

    def test_lock_still_checks_actual_behavior(self):
        w, pin = self.stage()
        with self.assertRaisesRegex(Refusal, "artifact_mismatch"):
            w.claim_simulation(
                pin, self.env | self.b | {"memory": canonical({"different": True})}
            )
        self.assertFalse(self.registrations)

    def test_duplicate_registration_and_wrong_world(self):
        def duplicate():
            yield Endpoint("port", {}, lambda args: None, lambda: True)

        with self.assertRaisesRegex(Refusal, "duplicate_provider"):
            Catalog(
                {}, {}, [duplicate, duplicate], lambda k, o: None, at_ns=0, busy=[], budget=1
            )
        self.d["scope"]["world"] = "physical"
        link(self.d)
        self.assertIsNone(self.scan().resolve()["error"])
        with self.assertRaisesRegex(ValueError, "wrong_world"):
            BoundArchive(self.archive, self.scan(), self.scan, lambda: 2)


if __name__ == "__main__":
    unittest.main()
