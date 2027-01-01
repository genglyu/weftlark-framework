"""One local artifact history, fresh execution identity on each rollout or rollback."""

import tempfile
import unittest
from pathlib import Path

from weftlark.lock import (
    BEHAVIOR,
    ENVIRONMENT,
    OPTIONAL,
    Archive,
    Refusal,
    canonical,
    digest,
    parse,
    preflight,
)

SAMPLE = parse((Path(__file__).parents[1] / "protocol/profiles/runtime/lock-v1-cases.json").read_bytes())["sample"]


class Versions(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.archive = Archive(root.name)
        self.config = SAMPLE["binding"]["configure"]
        self.behavior = {k: None if k in OPTIONAL else k.encode() for k in BEHAVIOR}
        self.environment = {k: k.encode() for k in ENVIRONMENT}
        self.loaded = self.behavior | self.environment
        self.first = self.archive.publish(self.config, self.behavior)
        self.pin = self.prepare(self.first, "trial.1")

    def prepare(self, release, run, **overrides):
        return self.archive.prepare(
            release,
            overrides.get("config", self.config),
            overrides.get("env", self.environment),
            world=overrides.get("world", "simulation"),
            run=run,
        )

    def test_published_sample_from_real_bytes(self):
        self.assertEqual(self.pin, SAMPLE["pin"])
        record = self.archive.inspect(self.pin, self.loaded)
        self.assertEqual(record, SAMPLE)
        self.assertIsNone(preflight(canonical(record))["error"])

    def test_update_rollback_and_process_restart(self):
        self.archive.claim_simulation(self.pin, self.loaded)
        config = self.config | {"revision": "2"}
        behavior = self.behavior | {"model": b"weights"}
        second = self.archive.publish(config, behavior, parent=self.first)
        next_pin = self.prepare(second, "trial.3", config=config)
        receipt = self.archive.claim_simulation(next_pin, behavior | self.environment)
        self.assertEqual(receipt["release"]["parent"], self.first)
        self.assertNotEqual(second, self.first)
        restarted = Archive(self.archive.root)
        for stale in (
            self.pin,
            self.prepare(self.first, "trial.1", config=self.config | {"floor": 7}),
        ):
            with self.assertRaisesRegex(Refusal, "run_already_used"):
                restarted.claim_simulation(stale, self.loaded)
        third_pin = self.prepare(self.first, "trial.4")
        third = restarted.claim_simulation(third_pin, self.loaded)
        self.assertEqual(third["release"], SAMPLE["release"])
        self.assertNotEqual(third_pin, self.pin)

    def test_different_transport_has_no_effect_on_skill(self):
        env = self.environment | {"transport": b"queue"}
        new = self.prepare(self.first, "trial.2", env=env)
        with self.assertRaisesRegex(Refusal, "artifact_mismatch"):
            self.archive.claim_simulation(new, self.loaded)
        record = self.archive.claim_simulation(new, self.behavior | env)
        self.assertEqual(SAMPLE["release"], record["release"])
        self.assertNotEqual(record["pin"], self.pin)

    def test_simulation_rejects_physical_installation(self):
        pin = self.prepare(self.first, "physical.1", world="physical")
        with self.assertRaisesRegex(Refusal, "wrong_world"):
            self.archive.claim_simulation(pin, self.loaded)

    def test_modified_storage_and_unchanged_skill_tag(self):
        with self.assertRaisesRegex(Refusal, "unchanged_revision"):
            self.archive.publish(
                self.config, self.behavior | {"skill": b"other"}, parent=self.first
            )
        with self.assertRaisesRegex(Refusal, "unchanged_criterion"):
            self.archive.publish(
                self.config, self.behavior | {"verifier": b"other"}, parent=self.first
            )
        (self.archive.root / digest(b"skill")).write_bytes(b"other")
        with self.assertRaisesRegex(Refusal, "artifact_mismatch"):
            self.archive.read(digest(b"skill"))
        with self.assertRaisesRegex(Refusal, "artifact_mismatch"):
            self.archive.put(b"skill")
