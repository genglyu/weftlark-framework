#!/bin/sh
# Offline checks, from the framework root. No device or agent access.
set -eu
cd "$(dirname "$0")/.."

usage() {
    echo 'Usage: tools/check.sh [core|docs|proofs|components|current]'
    echo '  core       Only the offline Rust core, with and without alloc'
    echo '  docs       Pinned reference, static OpenAPI export and agent guides'
    echo '  proofs     Optional Kani checks of the Rust API (see docs/verification.md)'
    echo '  components Installation and example isolation checks'
    echo '  current    Rust workspaces, examples and protocol checks'
    echo '  No arguments: current. See weftlark-python for records and sim.'
}

if [ "$#" -gt 1 ]; then usage >&2; exit 2; fi
if [ "$#" -eq 1 ]; then
    case $1 in
        -h|--help) usage; exit 0 ;;
        core|docs|proofs|components|current) ;;
        *) usage >&2; exit 2 ;;
    esac
fi
: "${PYTHON:=python3}"
export PYTHON
# A number of the independent probes use Python assertions.
unset PYTHONOPTIMIZE
check_core() {
    echo '== Standalone core =='
    cargo build --locked --offline --release
    cargo test --locked --offline --release --no-default-features
    cargo test --locked --offline --release --features alloc
}
check_docs() {
    echo '== Protocol and read-only reference =='
    "$PYTHON" -B tools/export_reference.py --check
    "$PYTHON" -B -m unittest tools.checks.reference_export tools.checks.layout.RepositoryTests
}
check_workspaces() {
    "$PYTHON" -B -m unittest tools.checks.layout.WorkspaceTests
}

case ${1-default} in
    core) check_core; exit ;;
    proofs) exec "$PYTHON" -B tools/verification/check.py ;;
    components) check_workspaces; exec "$PYTHON" -B -m tools.checks.components ;;
esac

# These integration checks feed the outputs of several workspaces to one another.
export CARGO_TARGET_DIR="${CARGO_TARGET_DIR:-$PWD/target}"
bin="$CARGO_TARGET_DIR/release"
if [ ! -f protocol/VERSION ]; then
    echo 'Run git submodule update --init --recursive first' >&2
    exit 1
fi

check_current() {
    check_core
    check_docs
    check_workspaces
    echo '== Current framework and protocol =='
    cargo build --manifest-path crates/Cargo.toml --locked --workspace --release
    cargo test --manifest-path crates/Cargo.toml --locked --workspace --release
    cargo build --manifest-path examples/feedback/Cargo.toml --offline --locked --release
    "$PYTHON" -B protocol/checks/test_feedback.py -- "$bin/example-feedback"
    cargo build --manifest-path examples/feedback/Cargo.toml --offline --locked --release --example completion
    "$PYTHON" -B protocol/checks/test_completion.py -- "$bin/examples/completion" --check
    cargo test --manifest-path examples/feedback/Cargo.toml --offline --locked --release --test completion
    cargo build --manifest-path examples/feedback/Cargo.toml --offline --locked --release --example tray
    cargo build --manifest-path examples/feedback/Cargo.toml --offline --locked --release --example deliberation
    "$PYTHON" -B protocol/checks/test_deliberation.py -- "$bin/examples/deliberation"
    "$PYTHON" -B tools/checks/deliberation.py "$bin/examples/deliberation"
    cargo build --manifest-path examples/feedback/Cargo.toml --offline --locked --release --example hypothesis
    "$PYTHON" -B protocol/checks/test_hypothesis.py -- "$bin/examples/hypothesis"
    "$PYTHON" -B tools/checks/hypothesis.py "$bin/examples/hypothesis"
    cargo build --manifest-path examples/feedback/Cargo.toml --offline --locked --release --example model_revision
    "$PYTHON" -B protocol/checks/test_model_revision.py -- "$bin/examples/model_revision"
    "$PYTHON" -B tools/checks/model_revision.py "$bin/examples/model_revision"
    "$PYTHON" -B protocol/checks/test_reconsideration.py -- "$bin/examples/tray" --check
    cargo test --manifest-path examples/feedback/Cargo.toml --offline --locked --release --example tray
    "$PYTHON" -B tools/checks/tray.py "$bin/examples/tray"
    cargo build --manifest-path examples/feedback/Cargo.toml --offline --locked --release --example docking
    "$PYTHON" -B protocol/checks/test_cross_review.py -- "$bin/examples/docking" --check
    "$PYTHON" -B protocol/checks/test_active_observation.py -- "$bin/examples/docking" --check-observation
    "$PYTHON" -B protocol/checks/test_evidence_window.py -- "$bin/examples/docking" --check-window
    cargo test --manifest-path examples/feedback/Cargo.toml --offline --locked --release --example docking
    for batch in round1 round2; do
        "$PYTHON" -B tools/checks/docking.py "$batch" > /dev/null
    done
    cargo build --manifest-path examples/feedback/export/Cargo.toml --locked --release
    "$PYTHON" -B tools/checks/feedback.py "$bin/export-feedback" "$bin/weftlark-replay"
    # Compile each group alone so feature unification cannot hide a missing dependency.
    for group in core component view grove wire; do
        cargo build --manifest-path examples/Cargo.toml --locked --release --features "$group" --examples
    done
    cargo test --manifest-path examples/Cargo.toml --locked --release --features grove --example shared
    cargo test --manifest-path examples/Cargo.toml --locked --release --features core --test slide_probe
    cargo test --manifest-path examples/Cargo.toml --locked --release --features component,wire --test component_membership
    cargo test --manifest-path examples/Cargo.toml --locked --release --features wire \
        --example plan_review --example slide_memory
    # Build both headless and view variants without a browser or Node.
    cargo build --manifest-path examples/crossing/Cargo.toml --locked --release
    cargo build --manifest-path examples/crossing/Cargo.toml --locked --release \
        --target-dir "$CARGO_TARGET_DIR/crossing-view" --features view
    "$bin/examples/skills"
    "$bin/examples/wrist_components"
    "$bin/examples/routine_pick"
    "$bin/examples/share_catalog"

    "$PYTHON" -B -m unittest discover -s protocol
    "$PYTHON" -B protocol/checks/test_identification.py -- "$bin/weftlark-identify"
    "$PYTHON" -B protocol/checks/test_recovery.py -- "$bin/weftlark-recovery"
    "$PYTHON" -B protocol/checks/test_discrimination.py -- "$bin/examples/discriminate"
    "$PYTHON" -B protocol/checks/test_self_model.py -- "$bin/examples/self_model"
    "$PYTHON" -B protocol/checks/test_branches.py -- "$bin/examples/branch_selection"
    "$PYTHON" -B protocol/checks/test_coverage.py -- "$bin/examples/branch_selection" --coverage
    "$PYTHON" -B protocol/checks/test_achievement.py -- "$bin/examples/branch_selection" --achievement
    "$PYTHON" -B protocol/checks/test_abstraction.py -- "$bin/examples/abstraction"
    "$PYTHON" -B protocol/checks/test_exchange.py -- "$bin/examples/branch_selection"
    "$PYTHON" -B protocol/conformance.py --lock -- "$bin/weftlark-lock"
    "$PYTHON" -B protocol/conformance.py --capability -- "$bin/weftlark-capability"
    "$PYTHON" -B protocol/checks/test_capability_set.py -- "$bin/weftlark-capability"
    "$PYTHON" -B protocol/conformance.py --membership -- "$bin/weftlark-membership"
    "$PYTHON" -B protocol/conformance.py --use -- "$bin/weftlark-use"
    "$PYTHON" -B protocol/conformance.py --use2 -- "$bin/weftlark-use" --use2
    "$PYTHON" -B protocol/conformance.py --learning -- "$bin/weftlark-learn"
    "$PYTHON" -B protocol/checks/test_comparison.py -- "$bin/weftlark-learn"
    "$PYTHON" -B protocol/conformance.py --authoring -- "$bin/weftlark-author"
    "$PYTHON" -B protocol/conformance.py --collective -- "$bin/weftlark-collective"
    "$PYTHON" -B protocol/checks/test_sensor_view.py -- "$bin/weftlark-sensor-view"
    "$PYTHON" -B protocol/conformance.py --forecast -- "$bin/weftlark-forecast"
    "$PYTHON" -B protocol/conformance.py --residual -- "$bin/weftlark-residual"
    "$PYTHON" -B protocol/conformance.py --sampling -- "$bin/weftlark-sampling"
    "$PYTHON" -B protocol/conformance.py --transition -- "$bin/weftlark-transition"
}

case ${1-current} in
    docs) check_docs ;;
    current) check_current ;;
esac
