"""Check the static reference without opening a socket or running a controller."""

import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import export_reference as exporter

try:
    from jsonschema import Draft202012Validator
    from openapi_spec_validator import validate
except ImportError:
    validate = None


class ReferenceExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name) / "site"
        exporter.export(cls.root)
        cls.doc = json.loads((cls.root / "openapi.json").read_bytes())

    def test_static_contents_and_line_fidelity(self):
        root = self.root
        ops, cases = exporter.ref.examples()
        expected = {"LICENSE", "openapi.json", "catalog.json", "schemas/event.json", "schemas/reply.json"}
        for category, records in (("operations", ops), ("cases", cases)):
            for key, record in records.items():
                path = f"{category}/{key}.json"
                expected.add(path)
                self.assertEqual(json.loads((root / path).read_bytes()), record)
        self.assertEqual(expected, {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()})
        self.assertEqual((root / "LICENSE").read_bytes(), (exporter.PROTOCOL / "LICENSE").read_bytes())
        self.assertEqual(json.loads((root / "catalog.json").read_bytes()), exporter.ref.catalog(ops, cases))
        for kind in ("event", "reply"):
            self.assertEqual(json.loads((root / f"schemas/{kind}.json").read_bytes()), exporter.ref.schema(kind))

    def test_guide_examples_distinguish_authority_and_outcome(self):
        def steps(key):
            return json.loads((self.root / "cases" / f"{key}.json").read_bytes())["steps"]

        rejected, accepted = steps("T-09")[4:6]
        self.assertEqual(json.loads(rejected["line"])["by"], "advisor")
        self.assertEqual(rejected["expected"]["code"], "wrong_role")
        self.assertIsNone(rejected["expected"]["write"])
        self.assertEqual(json.loads(accepted["line"])["by"], "writer")
        self.assertIsNotNone(accepted["expected"]["write"])
        missing = steps("C4-01")[-1]["expected"]
        self.assertEqual((missing["code"], missing["outcome"]), ("missing_proof", "unknown"))
        self.assertEqual(steps("C1-01")[-1]["expected"]["outcome"], "success")

    def test_only_read_only_paths(self):
        paths = self.doc["paths"]
        self.assertEqual(set(paths), {
            "/catalog.json", "/operations/{name}.json", "/cases/{id}.json", "/schemas/{kind}.json",
        })
        self.assertEqual(self.doc["servers"][0]["url"], ".")
        ids = set()
        for item in paths.values():
            self.assertEqual(set(item), {"get"})
            self.assertNotIn("requestBody", item["get"])
            ids.add(item["get"]["operationId"])
        self.assertEqual(ids, {"getCatalog", "getOperation", "getCase", "getSchema"})

    def test_refuses_existing_or_stale_export(self):
        with self.assertRaises(FileExistsError):
            exporter.export(self.root)
        missing = self.root.parent / "missing"
        with patch.object(exporter, "SPEC", missing), self.assertRaisesRegex(ValueError, "Stale"):
            exporter.export(missing)
        self.assertFalse(missing.exists())

    def test_guide_references(self):
        for name in ("llms.txt", "AGENTS.md", "docs/reference.md"):
            path = exporter.ROOT / name
            links = re.findall(r"\]\(([^)#]+)", path.read_text(encoding="utf-8"))
            self.assertTrue(links, name)
            for target in links:
                if "://" not in target:
                    self.assertTrue((path.parent / target).exists(), (name, target))

    @unittest.skipUnless(validate, "optional OpenAPI validation (required in CI)")
    def test_openapi_and_every_declared_response(self):
        validate(self.doc)
        for route, path_item in self.doc["paths"].items():
            operation = path_item["get"]
            schema = operation["responses"]["200"]["content"]["application/json"]["schema"]
            # Resolve response references against this document, with network lookup disabled.
            reader = Draft202012Validator({**schema, "components": self.doc["components"]})
            glob = re.sub(r"\{\w+\}", "*", route.lstrip("/"))
            matches = list(self.root.glob(glob))
            self.assertTrue(matches, route)
            for path in matches:
                if "parameters" in operation:
                    param = Draft202012Validator(operation["parameters"][0]["schema"])
                    param.validate(path.stem)
                    self.assertFalse(param.is_valid(path.stem + "\n"))
                reader.validate(json.loads(path.read_bytes()))
