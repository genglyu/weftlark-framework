"""Check standalone Rust installs without using the checkout's build artifacts."""

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def cargo(directory, env, *args, reject=False):
    result = subprocess.run(
        ["cargo", "--offline", *args],
        cwd=directory,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    if reject:
        assert result.returncode, ("unexpected success", args)
        return result.stderr
    if result.returncode:
        raise AssertionError((args, result.stderr))
    return result.stdout


def copy_crate(destination, path):
    source, target = ROOT / path, destination / path
    target.mkdir(parents=True)
    shutil.copyfile(source / "Cargo.toml", target / "Cargo.toml")
    shutil.copytree(source / "src", target / "src")


def consumer(work, env, package, path, probe):
    app = work / f"use-{package}"
    (app / "src").mkdir(parents=True)
    (app / "Cargo.toml").write_text(
        f"""[workspace]
[package]
name = "use-{package}"
version = "0.0.0"
edition = "2024"
[dependencies]
{package} = {{ path = "../{path}", default-features = false }}
"""
    )
    (app / "src/main.rs").write_text(f"fn main() {{ {probe} }}\n")
    cargo(app, env, "generate-lockfile")
    cargo(app, env, "run", "--locked")


def standalone(work, env):
    home = work / "empty-home"
    home.mkdir()
    cold = env | {"CARGO_HOME": str(home)}
    tree = work / "framework"
    copy_crate(tree, ".")
    shutil.copyfile(ROOT / "Cargo.lock", tree / "Cargo.lock")
    for features in ([], ["--features", "alloc"]):
        output = cargo(tree, cold, "build", "--locked", "--message-format=json", *features)
        records = [json.loads(line) for line in output.splitlines()]
        (lib,) = [r for r in records if r["reason"] == "compiler-artifact"]
        assert lib["target"]["name"] == "weftlark" and lib["target"]["kind"] == ["lib"]
        assert lib["executable"] is None and ("alloc" in lib["features"]) == bool(features)
    consumer(work, cold, "weftlark", "framework", 'assert!(weftlark::Id::is_token("probe"));')

    # A complete checkout must not auto-discover commands in examples/.
    full = cargo(ROOT, cold, "metadata", "--locked", "--no-deps", "--format-version=1")
    (core,) = json.loads(full)["packages"]
    assert core["name"] == "weftlark" and not core["dependencies"]
    assert all({"bin", "example"}.isdisjoint(t["kind"]) for t in core["targets"])

    # Grove inherits the shared package fields but needs no sibling source or registry.
    copy_crate(tree, "crates/grove")
    shutil.copyfile(ROOT / "crates/Cargo.toml", tree / "crates/Cargo.toml")
    consumer(
        work,
        cold,
        "weftlark-grove",
        "framework/crates/grove",
        "let _ = weftlark_grove::Limits { through: 1, events: 1, pending: 1 };",
    )
    assert not (home / "registry").exists()
    print("Core built with and without alloc. Core and Grove path consumers used no registry.")


def components(work, env):
    # Resolve the locked component workspace in a tree that never contained examples.
    tree = work / "framework"
    crates = tree / "crates"
    shutil.copyfile(ROOT / "crates/Cargo.lock", crates / "Cargo.lock")
    for manifest in (ROOT / "crates").glob("*/Cargo.toml"):
        if manifest.parent.name != "grove":
            copy_crate(tree, manifest.parent.relative_to(ROOT))
    data = json.loads(cargo(crates, env, "metadata", "--locked", "--format-version=1"))
    for package in data["packages"]:
        if package["source"] is None:
            assert Path(package["manifest_path"]).is_relative_to(tree)
            assert all("example" not in t["kind"] for t in package["targets"])
    deps = cargo(
        crates,
        env,
        "tree",
        "--locked",
        "-p",
        "weftlark-view",
        "--prefix=none",
        "-e",
        "normal,build",
    )
    names = {line.split()[0] for line in deps.splitlines()}
    assert "weftlark-view" in names and names.isdisjoint({"weftlark-wire", "sha2"}), names
    print("Components resolved without examples. View used neither Wire nor sha2.")


def example(work, env):
    root = work / "install"
    args = ("install", "--path", "examples", "--locked", "--example", "skills", "--root", root)
    reason = cargo(ROOT, env, *args, reject=True)
    assert "skills" in reason and "core" in reason, reason
    assert not list((root / "bin").glob("*"))
    cargo(ROOT, env, *args, "--features", "core")
    (installed,) = (root / "bin").iterdir()
    assert installed.is_file() and installed.stem == "skills" and os.access(installed, os.X_OK)
    print("Installing skills required its feature and installed just that executable.")


def main():
    target = Path(os.environ.get("CARGO_TARGET_DIR") or ROOT / "target")
    target.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="weftlark-components-", dir=target) as directory:
        work = Path(directory).resolve()
        env = os.environ | {
            "CARGO_NET_OFFLINE": "true",
            "CARGO_TARGET_DIR": str(work / "target"),
            "TMPDIR": str(work),
        }
        if env.get("CARGO_HOME"):
            env["CARGO_HOME"] = str(Path(env["CARGO_HOME"]).resolve())
        standalone(work, env)
        components(work, env)
        example(work, env)


if __name__ == "__main__":
    main()
