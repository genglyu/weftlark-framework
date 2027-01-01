"""Read-only review without MuJoCo, driver code or the Rust extension."""

import argparse
from functools import lru_cache
from pathlib import Path
from random import Random
from xml.etree import ElementTree

from examples.catch import audit as original
from examples.catch import bench, plan, policy
from weftlark.capability import identity, resolve
from weftlark.lock import DIGEST, canonical, digest, parse, require, verify

from . import matrix

DIRECT = ["optical.catch", "jaw.pair", "depth", "local.program", "trigger"]
VIA_ARRAY = DIRECT[:-1] + ["range.to.gate", "select.centre", "array"]


def inventory(entry, actual):
    """Cross-check the sampled addresses, including sensors never selected."""
    rng = Random(entry["seed"])
    switch, array, depth, unknown = rng.sample(range(100, 9999), 4)
    layout = [(310, depth)]
    route = entry["route"]
    if route != "converted":
        layout.append((101, switch))
    if route != "direct":
        layout.append((207, array))
    if route in ("both", "fallback"):
        layout.append((999, unknown))
    rng.shuffle(layout)
    registers = [
        [model, serial, j, 2000, 1]
        for model, serial in layout
        for j in range(3 if model == 207 else 1)
    ]
    require(actual == registers, "sensor_enumeration")
    require(
        [(m["model"], m["serial"]) for m in entry["modules"]] == layout, "fixture_inventory"
    )
    require(
        entry["ignored"] == ([["unsupported", unknown]] if len(layout) == 4 else []),
        "unrecognized_provider",
    )


def comparable(record):
    """Discard only the run name and per-run pin. Keep every sample and truth coordinate."""
    normalized = parse(canonical(record))
    for key in ("run", "pin"):
        del normalized["result"][key]
    for event in normalized["events"]:
        del event["pin"]
    return identity(normalized)


def accepted(row):
    if bench.Scene(**row["scene"]) in plan.HOLDOUT:
        return plan.acceptable(row)
    return (
        row["grade"] == "success"
        and row["truth"]
        and not row["false_release"]
        and row["dispatches"] == row["receipts"] == 5
        and row["attention"] == 0
        and not row["requests"]
        and row["clearance_mm"] >= 3
    )


class Review:
    def __init__(self, folder):
        self.folder = folder
        self.read = lru_cache(maxsize=256)(self._read)
        self.data = parse((folder / "study.json").read_bytes())
        self.pins, self.names, self.goals, self.requests = set(), set(), set(), set()
        self.release = self.obj(matrix.RELEASE)
        self.files = matrix.unchanged()
        self.ports = parse((matrix.BASE / "protocol/profiles/runtime/capability-v1-optical-ports.json").read_bytes())["ports"]

    def _read(self, key):
        require(DIGEST.fullmatch(key), "invalid_object_key")
        raw = (self.folder / "objects" / key).read_bytes()
        require(digest(raw) == key, "content_changed")
        return raw

    def obj(self, key):
        return parse(self.read(key))

    def resolve(self, key, expected):
        snapshot = self.obj(key)
        result = resolve(snapshot)
        require(canonical(result) == canonical(expected), "resolver_disagreement")
        require(snapshot["scope"]["world"] == "simulation", "wrong_world")
        self.goals.add(identity(snapshot["goal"]))
        self.requests.add(identity(snapshot["offers"]["optical.catch"]))
        return snapshot

    def binding(self, pin):
        require(pin not in self.pins, "reused_pin")
        self.pins.add(pin)
        item = self.obj(pin)
        require(item["run"] not in self.names, "reused_run")
        self.names.add(item["run"])
        installed = self.release["artifacts"] | item["artifacts"]
        for ref in installed.values():
            if ref is not None:
                self.read(ref)
        verify(self.release, item, pin, installed)
        require(
            item["world"] == "simulation" and item["configure"] == bench.configuration(),
            "binding",
        )
        claim = identity([item["run"], item["configure"]["resource"]])
        require(
            (self.folder / "objects" / ("used-" + claim)).read_bytes() == self.read(pin),
            "unclaimed",
        )
        return item

    def wiring(self, binding, entry, adapted):
        artifacts = binding["artifacts"]
        host = self.obj(artifacts["adapter"])
        require(host["base"] == self.files["examples/catch/mujoco_plant.py"], "base_adapter")
        self.read(host["base"])
        self.read(host["host"])
        expect = dict(plan=host["plan"], plan_id=host["plan_id"], error=None, reasons=[])
        initial = self.resolve(host["snapshot"], expect)
        snapshot = self.resolve(entry["rechecked"], expect)
        require(initial == snapshot, "fixture_changed_at_claim")
        context = self.obj(snapshot["scope"]["context"])
        for ref in self.obj(context["source"]).values():
            self.read(ref)
        if "plan_id" in entry:
            require(entry["plan_id"] == host["plan_id"], "reported_plan")
        installed = self.obj(artifacts["plant"])
        xml = ElementTree.fromstring(self.read(installed["model"]))
        sensors = xml.findall("sensor/rangefinder")
        actual = [list(map(int, s.get("user").split())) for s in sensors]
        sites = {s.get("name"): s for s in xml.findall("worldbody/site")}
        if "modules" in entry:
            inventory(entry, actual)
            for i, (kind, _, _, _, _) in enumerate(actual):
                if kind == 101:
                    axis = "0 -1 0" if entry["route"] == "fallback" else "0 1 0"
                    require(
                        sites[sensors[i].get("site")].get("zaxis") == axis, "wrong_orientation"
                    )
        picked = {}
        route = []
        for step in host["plan"]["steps"]:
            name = step["provider"]
            offer = snapshot["offers"][name]
            proof = snapshot["checks"][name]
            evidence = self.obj(proof["evidence"])
            require(
                evidence["provider"] == name
                and evidence["host"] == snapshot["scope"]
                and evidence["available"] == proof["available"],
                "qualification",
            )
            schema = self.obj(offer["port"]["schema"])
            require(
                schema == self.ports[schema["interface"].split(".")[-1]], "unknown_contract"
            )
            for k, v in offer["port"].items():
                if k != "schema":
                    require(v == schema[k], "port_mismatch")
            self.read(offer["implementation"])
            if offer["calibration"] is not None:
                self.read(offer["calibration"])
            if offer["kind"] == "memory":
                choice = self.obj(offer["selection"])
                require(
                    choice["release"] == matrix.RELEASE
                    and choice["memory"]
                    == offer["implementation"]
                    == self.release["artifacts"]["memory"],
                    "wrong_memory",
                )
            if offer["kind"] != "sensor":
                route.append(name)
                continue
            role = schema["interface"].split(".")[-1]
            route.append(role)
            cal = self.obj(offer["calibration"])
            addresses = [v["address"] for v in cal["channels"]]
            require([actual[i] for i in addresses] == cal["registers"], "wrong_bus_address")
            for ch in cal["channels"]:
                site = sites[sensors[ch["address"]].get("site")]
                require(
                    ch["body"] == 0
                    and list(map(float, site.get("pos").split())) == ch["position"]
                    and site.get("zaxis") == ("0 0 -1" if role == "depth" else "0 1 0"),
                    "bad_calibration",
                )
            product, width = {"trigger": (101, 1), "array": (207, 3), "depth": (310, 1)}[role]
            require(
                cal["registers"]
                == [[product, int(name.split(".")[1]), j, 2000, 1] for j in range(width)],
                "wire_format",
            )
            tests = evidence["facts"]["trials"]
            require(
                evidence["facts"]["mounted"]
                and len(tests) == (2 if role == "trigger" else 4)
                and all(
                    ok is True
                    and (
                        abs(value - expected) <= 1e-9
                        if role == "depth"
                        else canonical(value) == canonical(expected)
                    )
                    for _, expected, _, value, ok in tests
                ),
                "unqualified_mount",
            )
            picked[name] = (role, addresses)
        require(route == (VIA_ARRAY if adapted else DIRECT), "unexpected_route")
        require(host["plan"]["delay_ns"] == ("810000" if adapted else "570000"), "delay")
        require(len(picked) == 2, "missing_witness")
        return picked

    def telemetry(self, entry, picked, record):
        observed = self.obj(entry["telemetry"])
        result = record["result"]
        writes = [
            [e["now"], e["seq"], e["values"]] for e in record["events"] if e["op"] == "commit"
        ]
        require(observed["writes"] == writes, "wrong_applied_setpoints")
        upper, lower = [], []
        for when, name, addresses, raw, decoded in observed["reads"]:
            role, expected = picked[name]
            require(addresses == expected and len(addresses) == len(raw), "wrong_read_address")
            if role == "depth":
                require(decoded == max(0.0, raw[0]), "wrong_depth")
                lower.append([when, round(decoded / 0.00005) * 50])
            else:
                if role == "array":
                    require(
                        decoded == [None if x < 0 else round(x * 1e6) for x in raw],
                        "wrong_format",
                    )
                    d = decoded[1]
                    bit = d is not None and 0 <= d <= 400000
                else:
                    bit = 0 <= raw[0] <= 0.4
                    require(decoded is bit, "wrong_switch")
                upper.append((when, bit))
        require(
            len(upper) == result["reads"] and len(lower) == result["range_queries"],
            "query_counts",
        )
        require(
            [t for t, _ in upper] == [i * policy.STEP for i in range(len(upper))],
            "sampling_time",
        )
        points = [
            [0, record["initial"]],
            *record["checks"],
            [bench.STEPS * policy.STEP, record["final"]],
        ]
        expected = (
            []
            if result["scene"]["fault"] == "stuck_proof"
            else [[t, v[1]] for t, v in points if v and v[0]]
        )
        require(lower == expected, "witness_provenance")
        frames = []
        for t, bit in upper:
            f = result["scene"]["fault"]
            if f == "covered":
                bit = False
            if (
                f == "stuck"
                or (f == "glare" and 10000000 <= t <= 18000000)
                or (f == "pulse" and t == 10000000)
            ):
                bit = True
            value = (125 if f == "dim" else 235) if bit else 20
            at = t + (100000000 if f == "delayed" else 0)
            # The original FIFO is serviced only while the skill still
            # samples. A queued frame after the trigger is never delivered.
            if at <= upper[-1][0]:
                frames.append([at, t, [value]])
        delivered = [
            [e["now"], e["sampled_ns"], e["values"]]
            for e in record["events"]
            if e["op"] == "observe"
        ]
        require(frames == delivered, "trigger_provenance")

    def episode(self, entry, route):
        row = entry["row"]
        record = self.obj(row["evidence"])
        require(
            canonical(row) == canonical(record["result"] | {"evidence": row["evidence"]}),
            "reported_row",
        )
        binding = self.binding(row["pin"])
        original.validate(binding, self.release, record)
        if route == "original":
            require(
                binding["artifacts"]["adapter"] == self.files["examples/catch/mujoco_plant.py"],
                "wrong_reference",
            )
        else:
            picked = self.wiring(binding, entry, route in ("converted", "fallback"))
            self.telemetry(entry, picked, record)
        return comparable(record)

    def pairs(self):
        groups = {}
        for entry in self.data["rows"]:
            row, route, seed = entry["row"], entry["route"], entry["seed"]
            scene = bench.Scene(**row["scene"])
            i = matrix.SCENES.index(scene)
            require(row["run"] == f"plug.{i}.{route}.{seed}", "wrong_case")
            elapsed = entry["elapsed_ns"]
            require(
                all(type(v) is int and v >= 0 for v in elapsed.values())
                and elapsed["total"]
                == sum(
                    elapsed[k]
                    for k in (
                        "setup",
                        "discover",
                        "resolve_and_load",
                        "episode_including_claim",
                    )
                ),
                "timing_accounting",
            )
            require(accepted(row), "original_criterion")
            groups.setdefault(i, {})[route, seed] = self.episode(entry, route)
        require(set(groups) == set(range(len(matrix.SCENES))), "incomplete_scenes")
        required = {("original", 0)} | {(r, s) for r in matrix.ROUTES[1:] for s in matrix.SEEDS}
        for i, group in groups.items():
            require(
                set(group) == required and len(set(group.values())) == 1, f"pair_mismatch.{i}"
            )

    def run(self):
        data = self.data
        require(data["inputs"] == self.files and data["release"] == matrix.RELEASE, "unfrozen")
        require(data["seeds"] == list(matrix.SEEDS), "wrong_seeds")
        for ref in data["harness"].values():
            self.read(ref)
        self.pairs()
        from .review_controls import controls

        controls(self, data["controls"])
        require(len(self.goals) == len(self.requests) == 1, "requirements_changed")
        return dict(
            episodes=len(data["rows"]),
            unique_bindings=len(self.pins),
            goal=next(iter(self.goals)),
            request=next(iter(self.requests)),
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    print(Review(parser.parse_args().folder).run())
