#!/bin/sh
# Generate a fresh local evidence store. Runs only the small sphere simulation.
set -eu
cd "$(dirname "$0")/.."
python=${WEFTLARK_SIM_PYTHON:-python3}
out=${1:?Provide a new output path}
cargo build --manifest-path crates/Cargo.toml --target-dir "${CARGO_TARGET_DIR:-target}" --locked --release -p weftlark-wire
tools/build_sim.sh
export PYTHONPATH="$PWD/build/sim/exts/weftlark.sim${PYTHONPATH:+:$PYTHONPATH}"
"$python" -B -m unittest tests.test_catching
"$python" -B -m examples.catch.study "$out" --checker "${CARGO_TARGET_DIR:-target}/release/weftlark-learn"
"$python" -B -m examples.catch.audit "$out"
