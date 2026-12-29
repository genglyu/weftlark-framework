"""Lock 1 manifests, local artifact history and an independent offline preflight.

Only trusted loaders should build the inventory from the bytes they actually use.
The archive retains immutable content. Deciding what to approve is external.
"""

import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path

BEHAVIOR = {"skill", "monitor", "verifier", "planner", "arbiter", "model", "memory"}
OPTIONAL = {"planner", "arbiter", "model", "memory"}
ENVIRONMENT = {"runtime", "adapter", "transport", "plant", "calibration", "scenario"}
VERSIONS = {"lock": "1", "scope": "1", "base": "0.2"}
CONTRACT = {"profile", "frame", "skill", "revision", "mode", "criterion", "tick_ns", "ttl_ns"}
TOKEN = re.compile("[A-Za-z0-9_.-]+")
DIGEST = re.compile("[a-f0-9]{64}")


class Refusal(ValueError):
    """An input cannot be used to install a version."""


def require(test, error="invalid_lock"):
    if not test:
        raise Refusal(error)


def unique(pairs):
    values = dict(pairs)
    require(len(values) == len(pairs))
    return values


def parse(data):
    if isinstance(data, bytes):
        data = data.decode("utf-8")
    return json.loads(data, object_pairs_hook=unique)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def _matches(expr, value):
    return isinstance(value, str) and expr.fullmatch(value) is not None


def _fields(record, keys):
    return isinstance(record, dict) and record.keys() == keys


def _number(value, low, high):
    return type(value) is int and low <= value < high


def _axis(axis):
    return (
        _fields(axis, {"name", "unit", "min", "max", "max_step", "initial"})
        and _matches(TOKEN, axis["name"])
        and _matches(TOKEN, axis["unit"])
        and _number(axis["max_step"], 1, 2**31)
        and all(_number(axis[k], -(2**31), 2**31) for k in ("min", "max", "initial"))
        and axis["min"] < axis["max"]
        and axis["min"] <= axis["initial"] <= axis["max"]
    )


def contract(config):
    """Validate a configure record and project away deployment-specific fields."""
    error = "incompatible_profile"
    extra = {"resource", "clock", "context"}
    times = {"tick_ns", "ttl_ns"}
    require(
        _fields(config, CONTRACT | extra | {"v", "op", "inputs", "axes", "epoch", "floor"}),
        error,
    )
    require(config["op"] == "configure" and config["v"] == "0.2", error)
    require(all(_matches(TOKEN, config[k]) for k in (CONTRACT - times) | extra), error)
    require(_number(config["epoch"], 1, 2**32) and _number(config["floor"], 0, 2**32), error)
    require(all(_matches(re.compile("[1-9][0-9]{0,18}"), config[k]) for k in times), error)
    require(int(config["tick_ns"]) < int(config["ttl_ns"]) < 2**63, error)
    axes = config["axes"]
    require(isinstance(axes, list) and bool(axes) and all(map(_axis, axes)), error)
    require(len({a["name"] for a in axes}) == len(axes), error)
    inputs = config["inputs"]
    require(isinstance(inputs, list), error)
    for channel in inputs:
        require(
            _fields(channel, {"name", "unit"})
            and all(_matches(TOKEN, v) for v in channel.values()),
            error,
        )
    require(len({i["name"] for i in inputs}) == len(inputs), error)
    return {k: config[k] for k in CONTRACT} | {
        "inputs": inputs,
        "axes": [{k: v for k, v in a.items() if k != "initial"} for a in axes],
    }


def _artifacts(items, keys):
    require(_fields(items, keys))
    for name, value in items.items():
        require((name in OPTIONAL and value is None) or _matches(DIGEST, value))


def verify(release, binding, pin, installed):
    """Raise Refusal on the first failed check. Neither mint a pin nor grant control."""
    require(_fields(release, VERSIONS.keys() | {"parent", "contract", "artifacts"}))
    require(_fields(binding, {"lock", "release_id", "world", "run", "configure", "artifacts"}))
    require(isinstance(release["contract"], dict) and isinstance(binding["configure"], dict))
    require(all(type(release[k]) is str for k in VERSIONS) and type(binding["lock"]) is str)
    require(release["parent"] is None or _matches(DIGEST, release["parent"]))
    require(binding["world"] in ("simulation", "physical") and _matches(TOKEN, binding["run"]))
    require(_matches(DIGEST, pin) and _matches(DIGEST, binding["release_id"]))
    _artifacts(release["artifacts"], BEHAVIOR)
    _artifacts(binding["artifacts"], ENVIRONMENT)
    _artifacts(installed, BEHAVIOR | ENVIRONMENT)
    require(
        binding["lock"] == "1" and all(release[k] == v for k, v in VERSIONS.items()),
        "unsupported_lock",
    )
    # Python equality alone would conflate True, 1 and 1.0.
    expected = canonical(contract(binding["configure"]))
    require(canonical(release["contract"]) == expected, "incompatible_profile")
    require(digest(canonical(release)) == binding["release_id"], "wrong_release")
    require(digest(canonical(binding)) == pin, "wrong_binding")
    require(installed == release["artifacts"] | binding["artifacts"], "artifact_mismatch")


def inventory(artifacts):
    """Hash loaded bytes. An unused optional artifact must be explicitly None."""
    return {k: None if data is None else digest(data) for k, data in artifacts.items()}


class Archive:
    """Local append-only content store for staging versions, evidence and rollback.

    The caller must protect this directory and retain the approved IDs separately.
    Content-addressing detects changed bytes, it does not recover missing ones.
    """

    def __init__(self, path):
        self.root = Path(path)
        self.root.mkdir(parents=True, exist_ok=True)

    def read(self, key):
        require(_matches(DIGEST, key))
        data = (self.root / key).read_bytes()
        require(digest(data) == key, "artifact_mismatch")
        return data

    def put(self, data):
        key = digest(data)
        with tempfile.NamedTemporaryFile(dir=self.root) as temp:
            temp.write(data)
            temp.flush()
            try:
                os.link(temp.name, self.root / key)
            except FileExistsError:
                self.read(key)
        return key

    def _store(self, artifacts, keys):
        ids = inventory(artifacts)
        _artifacts(ids, keys)
        for name, data in artifacts.items():
            if data is not None:
                require(self.put(data) == ids[name], "artifact_mismatch")
        return ids

    def publish(self, config, behavior, *, parent=None):
        """Save a candidate. Preserve the old release and its evidence."""
        shape = contract(config)
        ids = self._store(behavior, BEHAVIOR)
        if parent is not None:
            old = parse(self.read(parent))
            _artifacts(old["artifacts"], BEHAVIOR)
            for name, label in (("skill", "revision"), ("verifier", "criterion")):
                if ids[name] != old["artifacts"][name]:
                    require(shape[label] != old["contract"][label], "unchanged_" + label)
        release = VERSIONS | {"parent": parent, "contract": shape, "artifacts": ids}
        return self.put(canonical(release))

    def prepare(self, release_id, config, environment, *, world, run):
        """Stage an immutable binding for separate review. Never choose 'latest'."""
        release = parse(self.read(release_id))
        binding = {
            "lock": "1",
            "release_id": release_id,
            "world": world,
            "run": run,
            "configure": config,
            "artifacts": self._store(environment, ENVIRONMENT),
        }
        raw = canonical(binding)
        verify(release, binding, digest(raw), release["artifacts"] | binding["artifacts"])
        return self.put(raw)

    def inspect(self, pin, artifacts):
        """Recheck the approved manifests and the independently loaded artifact bytes."""
        binding = parse(self.read(pin))
        release = parse(self.read(binding["release_id"]))
        installed = inventory(artifacts)
        verify(release, binding, pin, installed)
        return {"release": release, "binding": binding, "pin": pin, "installed": installed}

    def claim_simulation(self, pin, artifacts):
        """Consume a simulation run once in this archive, including across restarts.

        Keeping this reservation after a crash prevents accidental reuse. Device
        exclusivity and durable physical state require a separate platform driver.
        """
        record = self.inspect(pin, artifacts)
        binding = record["binding"]
        require(binding["world"] == "simulation", "wrong_world")
        slot = digest(canonical([binding["run"], binding["configure"]["resource"]]))
        try:
            os.link(self.root / pin, self.root / ("used-" + slot))
        except FileExistsError:
            raise Refusal("run_already_used") from None
        return record


def preflight(data):
    try:
        record = parse(data)
        require(_fields(record, {"release", "binding", "pin", "installed"}))
        verify(**record)
        return {
            "error": None,
            "release_id": record["binding"]["release_id"],
            "binding_id": record["pin"],
        }
    except Refusal as exc:
        code = str(exc)
    except (ValueError, RecursionError):
        code = "invalid_lock"
    return {"error": code, "release_id": None, "binding_id": None}


if __name__ == "__main__":
    for line in sys.stdin.buffer:
        print(json.dumps(preflight(line)), flush=True)
