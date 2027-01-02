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
    guide = (ROOT / "docs/framework.zh-CN.md").read_text(encoding="utf-8")
    _, snippet = guide.split("<!-- two-axis-profile -->\n```rust\n")
    profile, end, _ = snippet.partition("\n```")
    assert end and "assert!(profile.valid());" in profile
    consumer(work, cold, "weftlark", "framework", 'assert!(weftlark::Id::is_token("probe"));\n' + profile)
    print("The two-axis profile in the integration guide compiled and passed validation.")

    # A complete checkout must not auto-discover commands in examples/.
    full = cargo(ROOT, cold, "metadata", "--locked", "--no-deps", "--format-version=1")
    (core,) = json.loads(full)["packages"]
    assert core["name"] == "weftlark" and not core["dependencies"]
    assert all({"bin", "example"}.isdisjoint(t["kind"]) for t in core["targets"])

    # Each optional crate must work with only the core and shared package fields.
    for name, probe in (
        ("grove", "let _ = weftlark_grove::Limits { through: 1, events: 1, pending: 1 };"),
        ("component", "let _ = weftlark_component::Host::<()>::new();"),
        ("supervision", "let _ = weftlark_supervision::Progress::Ready;"),
    ):
        isolated = work / f"only-{name}"
        copy_crate(isolated, ".")
        copy_crate(isolated, f"crates/{name}")
        shutil.copyfile(ROOT / "crates/Cargo.toml", isolated / "crates/Cargo.toml")
        consumer(work, cold, f"weftlark-{name}", f"{isolated.name}/crates/{name}", probe)
    assert not (home / "registry").exists()
    feedback = work / "only-supervision"
    copy_crate(feedback, "examples/feedback")
    app = feedback / "examples/feedback"
    shutil.copyfile(ROOT / "examples/feedback/Cargo.lock", app / "Cargo.lock")
    cargo(app, cold, "run", "--locked")
    shutil.copytree(ROOT / "examples/feedback/examples", app / "examples")
    cases = cargo(app, cold, "run", "--locked", "--example", "completion")
    assert cases.splitlines()[1:] == [
        "in_rack\tpass\tnamed\t3\t0\t0",
        "occluded\tunknown\tnamed\t2\t0\t1",
        "skipped\tunknown\tnamed\t2\t0\t1",
        "slipped\tfail\tnamed\t2\t1\t0",
        "stale\tunknown\tnamed\t2\t0\t1",
    ]
    twins = cargo(app, cold, "run", "--locked", "--example", "docking")
    assert "twins  0->2  starts=2" in twins
    assert "0 0 1 1 1 0 0 0 184" in twins.splitlines()
    assert "2 2 1 0 0 0 1 1 184" in twins.splitlines()
    assert not (home / "registry").exists()
    print("Core, Grove, Component, Supervision and the feedback app used no registry.")


def components(work, env):
    # Resolve the locked component workspace in a tree that never contained examples.
    tree = work / "framework"
    crates = tree / "crates"
    for manifest in (ROOT / "crates").glob("*/Cargo.toml"):
        copy_crate(tree, manifest.parent.relative_to(ROOT))
    shutil.copyfile(ROOT / "crates/Cargo.toml", crates / "Cargo.toml")
    shutil.copyfile(ROOT / "crates/Cargo.lock", crates / "Cargo.lock")
    data = json.loads(cargo(crates, env, "metadata", "--locked", "--format-version=1"))
    cargo(crates, env, "check", "--locked", "--workspace")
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
    print("Components type-checked without examples. View used neither Wire nor sha2.")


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
