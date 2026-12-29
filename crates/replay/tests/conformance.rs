//! Exercise the same published runner as third-party peers. No protocol logic
//! is reimplemented in these tests. Only this workspace's adapter needs Python.
use std::path::{Path, PathBuf};
use std::process::Command;

const ADAPTER: &str = env!("CARGO_BIN_EXE_weftlark-replay");

fn root() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn python(args: &[&str]) {
    let python = std::env::var_os("PYTHON").unwrap_or_else(|| "python3".into());
    let result = Command::new(python)
        .current_dir(root())
        .arg("-B")
        .args(args)
        .status()
        .expect("install Python 3.10+ or set PYTHON for the offline conformance tests");
    assert!(result.success(), "Python runner failed for {args:?}");
}

#[test]
fn base_and_scope() {
    let version = std::fs::read_to_string(root().join("protocol/VERSION"))
        .expect("initialize the pinned protocol with git submodule update --init --recursive");
    assert_eq!(weftlark::PROTOCOL_VERSION, version.trim());
    python(&["protocol/conformance.py", "--", ADAPTER]);
    python(&[
        "protocol/conformance.py",
        "--scope",
        "--",
        ADAPTER,
        "--scope",
        "trial.1",
    ]);
}

#[test]
fn independent_python_peer() {
    python(&["-m", "tests.native.differential", ADAPTER]);
}

#[test]
fn hand_and_base() {
    python(&["-m", "examples.bridge", ADAPTER]);
}
