#!/bin/sh
# Reproducible checks for the default framework. No device access or elevated privileges.
set -eu
cd "$(dirname "$0")/.."
: "${PYTHON:=python3}"
export PYTHON
if [ ! -f protocol/VERSION ]; then
    echo 'Run git submodule update --init --recursive first' >&2
    exit 1
fi

cargo build --locked --workspace --release
cargo build --locked --release -p weftlark-wire --example identify_slide
cargo build --locked --release -p weftlark-wire --example recover_pick
cargo build --locked --release -p weftlark-wire --example recover_evidence
cargo build --locked --release -p weftlark-wire --example discriminate
cargo build --locked --release -p weftlark-wire --example self_model
cargo build --locked --release -p weftlark-wire --example branch_selection
cargo test --locked --workspace --release
cargo test --locked --release -p weftlark-wire --example plan_review
cargo run --locked --release --example skills
cargo run --locked --release -p weftlark-wire --example routine_pick
cargo run --locked --release -p weftlark-wire --example share_catalog
cargo run --locked --release -p weftlark-wire --example robo_harness | diff -u docs/validation/harness/author-run.json -
"$PYTHON" -B -m unittest discover -s protocol
"$PYTHON" -B protocol/test_identification.py -- "${CARGO_TARGET_DIR:-target}/release/weftlark-identify"
"$PYTHON" -B protocol/test_recovery.py -- "${CARGO_TARGET_DIR:-target}/release/weftlark-recovery"
"$PYTHON" -B protocol/test_discrimination.py -- "${CARGO_TARGET_DIR:-target}/release/examples/discriminate"
"$PYTHON" -B protocol/test_self_model.py -- "${CARGO_TARGET_DIR:-target}/release/examples/self_model"
"$PYTHON" -B protocol/test_branches.py -- "${CARGO_TARGET_DIR:-target}/release/examples/branch_selection"
"$PYTHON" -B protocol/test_coverage.py -- "${CARGO_TARGET_DIR:-target}/release/examples/branch_selection" --coverage
"$PYTHON" -B protocol/test_achievement.py -- "${CARGO_TARGET_DIR:-target}/release/examples/branch_selection" --achievement
"$PYTHON" -B protocol/test_exchange.py -- "${CARGO_TARGET_DIR:-target}/release/examples/branch_selection"
"$PYTHON" -IB docs/validation/task-recovery/recover_pick_test.py "${CARGO_TARGET_DIR:-target}/release/examples/recover_pick"
"$PYTHON" -IB docs/validation/recovery-evidence/test_evidence.py "${CARGO_TARGET_DIR:-target}/release/examples/recover_evidence"
"$PYTHON" -IB docs/validation/identification/replay.py "${CARGO_TARGET_DIR:-target}/release"
"$PYTHON" -B -m unittest discover -s tests
"$PYTHON" -B protocol/conformance.py -- "$PYTHON" -B examples/python_peer.py
"$PYTHON" -B protocol/conformance.py --scope -- "$PYTHON" -B examples/python_peer.py --scope trial.1
"$PYTHON" -B protocol/conformance.py --lock -- "${CARGO_TARGET_DIR:-target}/release/weftlark-lock"
"$PYTHON" -B protocol/conformance.py --lock -- "$PYTHON" -B -m weftlark.lock
"$PYTHON" -B protocol/conformance.py --capability -- "${CARGO_TARGET_DIR:-target}/release/weftlark-capability"
"$PYTHON" -B protocol/conformance.py --capability -- "$PYTHON" -B -m weftlark.capability
"$PYTHON" -B protocol/test_capability_set.py -- "${CARGO_TARGET_DIR:-target}/release/weftlark-capability"
for extension in membership use; do
    "$PYTHON" -B protocol/conformance.py "--$extension" -- "${CARGO_TARGET_DIR:-target}/release/weftlark-$extension"
    "$PYTHON" -B protocol/conformance.py "--$extension" -- "$PYTHON" -B examples/lifecycle_peer.py "$extension"
done
"$PYTHON" -B protocol/conformance.py --use2 -- "${CARGO_TARGET_DIR:-target}/release/weftlark-use" --use2
"$PYTHON" -B protocol/conformance.py --use2 -- "$PYTHON" -B examples/lifecycle_peer.py use2
ports=docs/validation/peripherals
"${CARGO_TARGET_DIR:-target}/release/weftlark-capability" < "$ports/catalog.json" | cmp - "$ports/answer.json"
"$PYTHON" -B -m weftlark.capability < "$ports/catalog.json" | cmp - "$ports/answer.json"

"$PYTHON" -B protocol/conformance.py --learning -- "${CARGO_TARGET_DIR:-target}/release/weftlark-learn"
"$PYTHON" -B protocol/test_comparison.py -- "${CARGO_TARGET_DIR:-target}/release/weftlark-learn"
"$PYTHON" -B protocol/conformance.py --authoring -- "${CARGO_TARGET_DIR:-target}/release/weftlark-author"
"$PYTHON" -B protocol/conformance.py --authoring -- "$PYTHON" -B -m weftlark.authoring
"$PYTHON" -B protocol/conformance.py --collective -- "${CARGO_TARGET_DIR:-target}/release/weftlark-collective"
"$PYTHON" -B protocol/conformance.py --forecast -- "${CARGO_TARGET_DIR:-target}/release/weftlark-forecast"
"$PYTHON" -B protocol/conformance.py --forecast -- "$PYTHON" -B -m weftlark.forecast
cargo build --locked --release -p weftlark-wire --example method_choice
methods=docs/validation/methods
"$PYTHON" -IB "$methods/check.py" "${CARGO_TARGET_DIR:-target}/release/examples/method_choice" \
    "${CARGO_TARGET_DIR:-target}/release/weftlark-forecast" | diff -u "$methods/results.json" -
"$PYTHON" -B protocol/conformance.py --residual -- "${CARGO_TARGET_DIR:-target}/release/weftlark-residual"
"$PYTHON" -B protocol/conformance.py --residual -- "$PYTHON" -B -m weftlark.residual
"$PYTHON" -B protocol/conformance.py --sampling -- "${CARGO_TARGET_DIR:-target}/release/weftlark-sampling"
"$PYTHON" -B protocol/conformance.py --sampling -- "$PYTHON" -B -m weftlark.sampling
"$PYTHON" -B protocol/conformance.py --transition -- "${CARGO_TARGET_DIR:-target}/release/weftlark-transition"
"$PYTHON" -B protocol/conformance.py --transition -- "$PYTHON" -B -m weftlark.transition

"$PYTHON" -B -m tests.native.dimensions "${CARGO_TARGET_DIR:-target}/release/weftlark-replay"
"$PYTHON" -B -m tests.native.capability "${CARGO_TARGET_DIR:-target}/release/weftlark-capability"
"$PYTHON" -B -m tests.native.capability_set "${CARGO_TARGET_DIR:-target}/release/weftlark-capability"
"$PYTHON" -B -m tests.native.lifecycle "${CARGO_TARGET_DIR:-target}/release"
"$PYTHON" -B -m tests.native.use2 "${CARGO_TARGET_DIR:-target}/release/weftlark-use"
"$PYTHON" -B -m tests.native.peer "${CARGO_TARGET_DIR:-target}/release/weftlark-peer"
"$PYTHON" -B -m tests.native.assistance "${CARGO_TARGET_DIR:-target}/release/weftlark-assistance"
"$PYTHON" -B -m tests.native.inquiry "${CARGO_TARGET_DIR:-target}/release/weftlark-inquiry"
"$PYTHON" -B -m tests.native.routine "${CARGO_TARGET_DIR:-target}/release/weftlark-routine"
feedback=docs/validation/routines/feedback
"$PYTHON" -IB "$feedback/replay.py" "${CARGO_TARGET_DIR:-target}/release/weftlark-routine" | diff -u "$feedback/results.json" -
"$PYTHON" -B -m tests.native.visibility "${CARGO_TARGET_DIR:-target}/release/weftlark-use" "${CARGO_TARGET_DIR:-target}/release/weftlark-visibility"
"$PYTHON" -B -m tests.native.hotplug
# The downstream build above supplies both examples, even outside this checkout.
"$PYTHON" -B -m examples.shared_dependencies "${CARGO_TARGET_DIR:-target}/release/shared-dependencies"
"$PYTHON" -B -m examples.write_gap "${CARGO_TARGET_DIR:-target}/release/shared-dependencies"
"$PYTHON" -B -m examples.station "${CARGO_TARGET_DIR:-target}/release"
"$PYTHON" -B -m tests.native.residual "${CARGO_TARGET_DIR:-target}/release/weftlark-residual"
"$PYTHON" -B -m tests.native.transition "${CARGO_TARGET_DIR:-target}/release/weftlark-transition"
"$PYTHON" -B -m tests.native.learning "${CARGO_TARGET_DIR:-target}/release/weftlark-learn"
"$PYTHON" -B -m tests.native.comparison "${CARGO_TARGET_DIR:-target}/release/weftlark-learn"
"$PYTHON" -B -m tests.native.authoring "${CARGO_TARGET_DIR:-target}/release"
"$PYTHON" -B -m tests.native.collective "${CARGO_TARGET_DIR:-target}/release"
if [ -n "${WEFTLARK_SIM_PYTHON:-}" ]; then
    sim_path=$(tools/build_sim.sh)
    PYTHONPATH="$sim_path${PYTHONPATH:+:$PYTHONPATH}" "$WEFTLARK_SIM_PYTHON" -B -m tests.native.discovery
    PYTHONPATH="$sim_path${PYTHONPATH:+:$PYTHONPATH}" "$WEFTLARK_SIM_PYTHON" -B -m tests.native.peripherals
    cargo build --locked --release -p weftlark-wire --example transition_lab
    "$WEFTLARK_SIM_PYTHON" -B -m examples.transition_lab --smoke
    "$WEFTLARK_SIM_PYTHON" -B -m tests.native.simulation \
        "${CARGO_TARGET_DIR:-target}/release/weftlark-replay"
    "$WEFTLARK_SIM_PYTHON" -B -m tests.native.rehearsal \
        "${CARGO_TARGET_DIR:-target}/release/weftlark-replay"
fi
