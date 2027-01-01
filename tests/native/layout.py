"""Repository conventions. Offline path checks use Python, workspace checks use Cargo."""

import json
import os
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROTOCOL = ROOT / "protocol"
SECTIONS = {
    "bindings", "cpp", "crates", "docs", "examples", "protocol", "src",
    "tests", "tools", "weftlark",
}
ENTRIES = {
    "AGENTS.md", "CMakeLists.txt", "CONTRIBUTING.md", "Cargo.lock", "Cargo.toml",
    "LICENSE", "README.md", "README.zh-CN.md", "ROADMAP.md", "THIRD_PARTY.md",
    "llms.txt", "pyproject.toml",
}
PROTOCOL_LINK = re.compile(
    r"https://github\.com/genglyu/weftlark-protocol/blob/(?:main|[0-9a-f]{40})/(.+)"
)
SNAKE = r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*"
KEBAB = r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*"


def sources():
    for section in sorted(SECTIONS - {"protocol"}):
        for parent, dirs, names in os.walk(ROOT / section):
            dirs[:] = [d for d in dirs if not d.startswith(".") and d not in {
                "target", "build", "dist", "node_modules", "__pycache__",
            }]
            for name in names:
                yield Path(parent, name)


def targets(page):
    for link in re.findall(r"\]\(([^#)\s]+)", page.read_text(encoding="utf-8")):
        cross_repo = PROTOCOL_LINK.fullmatch(link)
        if cross_repo:
            # General links should still resolve in the pinned checkout.
            yield (PROTOCOL / cross_repo[1]).resolve()
        elif "://" not in link and not link.startswith("mailto:"):
            yield (page.parent / link).resolve()


class RepositoryTests(unittest.TestCase):
    def test_public_tree(self):
        for name in ENTRIES:
            self.assertTrue((ROOT / name).is_file(), name)
        for name in SECTIONS:
            self.assertTrue((ROOT / name).is_dir(), name)
        for item in ROOT.iterdir():
            if item.name.startswith(".") or item.name in {"target", "build", "dist", "__pycache__"}:
                continue
            if item.name.endswith(".egg-info"):
                continue
            self.assertIn(item.name, SECTIONS if item.is_dir() else ENTRIES)
        for source in sources():
            parts = source.relative_to(ROOT).parts
            if parts[:2] == ("docs", "validation"):
                if len(parts) > 3:
                    self.assertRegex(parts[2], f"^{KEBAB}$", source)
                continue  # Historical studies retain their original language probes.
            if parts[0] == "src":
                self.assertEqual(source.suffix, ".rs", source)
            if source.suffix.lower() in {".cc", ".cpp", ".cxx", ".hh", ".hpp", ".hxx"}:
                self.assertTrue(parts[0] == "cpp" or parts[:2] == ("examples", "cpp"), source)
                self.assertIn(source.suffix, {".cpp", ".hpp"}, source)
            if source.suffix == ".rs" and parts[:-1] in {("examples",), ("examples", "rust")}:
                self.fail(f"Group Rust examples by feature under examples/rust/: {source}")
            if source.name in {"__init__.py", "__main__.py"}:
                continue
            if source.suffix in {".rs", ".py", ".cpp", ".hpp"}:
                style = KEBAB if source.suffix == ".rs" and source.parent.name == "bin" else SNAKE
                self.assertRegex(source.stem, f"^{style}$", source)

    def test_guides_and_protocol_paths(self):
        index = ROOT / "docs/README.md"
        linked = set(targets(index))
        for guide in index.parent.glob("*.md"):
            if guide != index:
                self.assertRegex(guide.name, rf"^{KEBAB}(?:\.zh-CN)?\.md$")
                self.assertIn(guide, linked, f"add {guide.name} to docs/README.md")
        pages = [ROOT / name for name in ENTRIES if name.endswith((".md", ".txt"))]
        pages.extend(p for p in sources() if p.suffix == ".md")
        # The current group also supports a checkout without archived studies.
        archive = ROOT / "docs/validation"
        archived = archive.is_dir()
        for page in pages:
            for path in targets(page):
                if not archived and path.is_relative_to(archive):
                    continue
                self.assertTrue(path.is_relative_to(ROOT) and path.exists(), (page, path))


def packages(workspace):
    raw = subprocess.check_output(
        ["cargo", "metadata", "--offline", "--locked", "--no-deps", "--format-version=1"],
        cwd=ROOT / workspace,
    )
    return json.loads(raw)["packages"]


class WorkspaceTests(unittest.TestCase):
    def test_root_and_optional_packages(self):
        (core,) = packages(".")
        self.assertEqual(core["name"], "weftlark")
        self.assertFalse(core["dependencies"])
        self.assertFalse(any("example" in t["kind"] or "bin" in t["kind"] for t in core["targets"]))
        members = packages("crates")
        self.assertEqual({Path(p["manifest_path"]) for p in members},
                         set((ROOT / "crates").glob("*/Cargo.toml")))
        libraries = {ROOT} | {Path(p["manifest_path"]).parent for p in members}
        for package in members:
            folder = Path(package["manifest_path"]).parent.name
            self.assertRegex(folder, f"^{KEBAB}$")
            self.assertEqual(package["name"], "weftlark-" + folder)
            for dep in package["dependencies"]:
                if "path" in dep and dep["kind"] != "dev":
                    self.assertIn(Path(dep["path"]).resolve(), libraries, (folder, dep["name"]))
            for target in package["targets"]:
                if "bin" in target["kind"]:
                    self.assertRegex(target["name"], f"^weftlark-{KEBAB}$")
                if "lib" in target["kind"]:
                    self.assertEqual(target["name"], package["name"].replace("-", "_"))
                self.assertNotIn("example", target["kind"])

    def test_examples_belong_to_features(self):
        (app,) = [p for p in packages("examples") if p["name"] == "weftlark-examples"]
        self.assertFalse(app["features"].get("default"))
        self.assertTrue(all(dep["optional"] for dep in app["dependencies"] if dep["kind"] is None))
        groups = ROOT / "examples/rust"
        self.assertFalse(list(groups.glob("*.rs")), "examples/rust/ needs a feature subdirectory")
        registered = set()
        for target in app["targets"]:
            if "example" not in target["kind"]:
                continue
            path = Path(target["src_path"])
            self.assertRegex(target["name"], f"^{SNAKE}$")
            feature = path.relative_to(groups).parts[0]
            self.assertIn(feature, target.get("required-features", []), path)
            registered.add(path)
        self.assertEqual(registered, {*groups.glob("*/*.rs"), *groups.glob("*/*/main.rs")})


if __name__ == "__main__":
    unittest.main()
