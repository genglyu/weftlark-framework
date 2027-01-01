#!/bin/sh
# Offline checks, from the framework root. No device or agent access.
set -eu
cd "$(dirname "$0")/.."

usage() {
    echo 'Usage: tools/check.sh [core|docs|proofs|components|current|records|sim]'
    echo '  core       Only the offline Rust core, with and without alloc'
    echo '  docs       Pinned reference, static OpenAPI export and agent guides'
    echo '  proofs     Optional Kani checks of the Rust API (see docs/verification.md)'
    echo '  components Installation and example isolation checks'
    echo '  current    Rust, protocol, Python and downstream checks without research records'
    echo '  records    Replay selected examples and compare saved results'
    echo '  sim        Native binding and MuJoCo checks (requires WEFTLARK_SIM_PYTHON)'
    echo '  No arguments: current + records, plus sim if WEFTLARK_SIM_PYTHON is set'
}

if [ "$#" -gt 1 ]; then usage >&2; exit 2; fi
if [ "$#" -eq 1 ]; then
    case $1 in
        -h|--help) usage; exit 0 ;;
        core|docs|proofs|components|current|records|sim) ;;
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
    "$PYTHON" -B -m unittest tests.native.reference_export tests.native.layout.RepositoryTests
}
check_workspaces() {
    "$PYTHON" -B -m unittest tests.native.layout.WorkspaceTests
}

case ${1-default} in
    core) check_core; exit ;;
    proofs) exec "$PYTHON" -B tools/verification/check.py ;;
    components) check_workspaces; exec "$PYTHON" -B -m tests.native.components ;;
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
    # Compile each group alone so feature unification cannot hide a missing dependency.
    for group in core component view grove wire; do
        cargo build --manifest-path examples/Cargo.toml --locked --release --features "$group" --examples
    done
    cargo test --manifest-path examples/Cargo.toml --locked --release --features core --test slide_probe
    cargo test --manifest-path examples/Cargo.toml --locked --release --features component,wire --test component_membership
    cargo test --manifest-path examples/Cargo.toml --locked --release --features wire \
        --example plan_review --example slide_memory
    # Keep the first binary headless for comparison. No browser or Node required.
    view_target="$CARGO_TARGET_DIR/crossing-view"
    cargo build --manifest-path examples/crossing/Cargo.toml --locked --release
    cargo build --manifest-path examples/crossing/Cargo.toml --locked --release \
        --target-dir "$view_target" --features view
    "$bin/examples/skills"
    "$bin/examples/wrist_components"
    "$bin/examples/routine_pick"
    "$bin/examples/share_catalog"

    # Base and Scope run in crates/replay/tests. These two also need examples/.
    "$PYTHON" -B -m tests.native.differential "$bin/weftlark-replay"
    "$PYTHON" -B -m examples.bridge "$bin/weftlark-replay"
    "$PYTHON" -B -m unittest discover -s protocol
    "$PYTHON" -B protocol/checks/test_identification.py -- "$bin/weftlark-identify"
    "$PYTHON" -B protocol/checks/test_recovery.py -- "$bin/weftlark-recovery"
    "$PYTHON" -B protocol/checks/test_discrimination.py -- "$bin/examples/discriminate"
    "$PYTHON" -B protocol/checks/test_self_model.py -- "$bin/examples/self_model"
    "$PYTHON" -B protocol/checks/test_branches.py -- "$bin/examples/branch_selection"
    "$PYTHON" -B protocol/checks/test_coverage.py -- "$bin/examples/branch_selection" --coverage
    "$PYTHON" -B protocol/checks/test_achievement.py -- "$bin/examples/branch_selection" --achievement
    "$PYTHON" -B protocol/checks/test_abstraction.py -- "$bin/examples/abstraction"
    "$PYTHON" -B -m tests.native.grove "$bin/examples/roost"
    "$PYTHON" -B -m tests.native.inspect_view "$bin/examples/inspect"
    "$PYTHON" -B -m tests.native.crossing "$bin/grove-crossing" "$view_target/release/grove-crossing"
    "$PYTHON" -B protocol/checks/test_exchange.py -- "$bin/examples/branch_selection"
    "$PYTHON" -B -m unittest discover -s tests
    "$PYTHON" -B protocol/conformance.py -- "$PYTHON" -B examples/python_peer.py
    "$PYTHON" -B protocol/conformance.py --scope -- "$PYTHON" -B examples/python_peer.py --scope trial.1
    "$PYTHON" -B protocol/conformance.py --lock -- "$bin/weftlark-lock"
    "$PYTHON" -B protocol/conformance.py --lock -- "$PYTHON" -B -m weftlark.lock
    "$PYTHON" -B protocol/conformance.py --capability -- "$bin/weftlark-capability"
    "$PYTHON" -B protocol/conformance.py --capability -- "$PYTHON" -B -m weftlark.capability
    "$PYTHON" -B protocol/checks/test_capability_set.py -- "$bin/weftlark-capability"
    for extension in membership use; do
        "$PYTHON" -B protocol/conformance.py "--$extension" -- "$bin/weftlark-$extension"
        "$PYTHON" -B protocol/conformance.py "--$extension" -- "$PYTHON" -B examples/lifecycle_peer.py "$extension"
    done
    "$PYTHON" -B protocol/conformance.py --use2 -- "$bin/weftlark-use" --use2
    "$PYTHON" -B protocol/conformance.py --use2 -- "$PYTHON" -B examples/lifecycle_peer.py use2
    "$PYTHON" -B protocol/conformance.py --learning -- "$bin/weftlark-learn"
    "$PYTHON" -B protocol/checks/test_comparison.py -- "$bin/weftlark-learn"
    "$PYTHON" -B protocol/conformance.py --authoring -- "$bin/weftlark-author"
    "$PYTHON" -B protocol/conformance.py --authoring -- "$PYTHON" -B -m weftlark.authoring
    "$PYTHON" -B protocol/conformance.py --collective -- "$bin/weftlark-collective"
    "$PYTHON" -B protocol/conformance.py --forecast -- "$bin/weftlark-forecast"
    "$PYTHON" -B protocol/conformance.py --forecast -- "$PYTHON" -B -m weftlark.forecast
    "$PYTHON" -B protocol/conformance.py --residual -- "$bin/weftlark-residual"
    "$PYTHON" -B protocol/conformance.py --residual -- "$PYTHON" -B -m weftlark.residual
    "$PYTHON" -B protocol/conformance.py --sampling -- "$bin/weftlark-sampling"
    "$PYTHON" -B protocol/conformance.py --sampling -- "$PYTHON" -B -m weftlark.sampling
    "$PYTHON" -B protocol/conformance.py --transition -- "$bin/weftlark-transition"
    "$PYTHON" -B protocol/conformance.py --transition -- "$PYTHON" -B -m weftlark.transition

    "$PYTHON" -B -m tests.native.dimensions "$bin/weftlark-replay"
    "$PYTHON" -B -m tests.native.capability "$bin/weftlark-capability"
    "$PYTHON" -B -m tests.native.capability_set "$bin/weftlark-capability"
    "$PYTHON" -B -m tests.native.lifecycle "$bin"
    "$PYTHON" -B -m tests.native.use2 "$bin/weftlark-use"
    "$PYTHON" -B -m tests.native.peer "$bin/weftlark-peer"
    "$PYTHON" -B -m tests.native.assistance "$bin/weftlark-assistance"
    "$PYTHON" -B -m tests.native.inquiry "$bin/weftlark-inquiry"
    "$PYTHON" -B -m tests.native.routine "$bin/weftlark-routine"
    "$PYTHON" -B -m tests.native.visibility "$bin/weftlark-use" "$bin/weftlark-visibility"
    "$PYTHON" -B -m tests.native.hotplug
    # The downstream build above supplies both examples, even outside this checkout.
    "$PYTHON" -B -m examples.shared_dependencies "$bin/shared-dependencies"
    "$PYTHON" -B -m examples.write_gap "$bin/shared-dependencies"
    "$PYTHON" -B -m examples.station "$bin"
    "$PYTHON" -B -m tests.native.residual "$bin/weftlark-residual"
    "$PYTHON" -B -m tests.native.transition "$bin/weftlark-transition"
    "$PYTHON" -B -m tests.native.learning "$bin/weftlark-learn"
    "$PYTHON" -B -m tests.native.comparison "$bin/weftlark-learn"
    "$PYTHON" -B -m tests.native.authoring "$bin"
    "$PYTHON" -B -m tests.native.collective "$bin"
}

# A POSIX pipeline can hide a producer that fails after emitting the expected bytes.
compare_record() {
    expected=$1
    shift
    "$@" > "$actual"
    diff -u "$expected" "$actual"
}

check_records() (
    echo '== Recorded examples and reference outputs =='
    actual=$(mktemp "${TMPDIR:-/tmp}/weftlark-check.XXXXXXXX")
    trap 'rm -f "$actual"' EXIT
    cargo build --manifest-path crates/Cargo.toml --locked --release -p weftlark-wire --bins
    cargo build --manifest-path examples/Cargo.toml --locked --release --features wire \
        --example identify_slide --example recover_pick --example recover_evidence \
        --example method_choice --example robo_harness
    cargo build --manifest-path examples/Cargo.toml --locked --release --features grove --example rail_budget
    "$PYTHON" -IB docs/validation/grove/rail_review.py "$bin/examples/rail_budget"
    "$PYTHON" -B -m unittest tests.native.program_record
    compare_record docs/validation/harness/author-run.json "$bin/examples/robo_harness"
    "$PYTHON" -IB docs/validation/task-recovery/recover_pick_test.py "$bin/examples/recover_pick"
    "$PYTHON" -IB docs/validation/recovery-evidence/test_evidence.py "$bin/examples/recover_evidence"
    "$PYTHON" -IB docs/validation/identification/replay.py "$bin"
    ports=docs/validation/peripherals
    compare_record "$ports/answer.json" "$bin/weftlark-capability" < "$ports/catalog.json"
    compare_record "$ports/answer.json" "$PYTHON" -B -m weftlark.capability < "$ports/catalog.json"
    methods=docs/validation/methods
    compare_record "$methods/results.json" "$PYTHON" -IB "$methods/check.py" \
        "$bin/examples/method_choice" "$bin/weftlark-forecast"
    feedback=docs/validation/routines/feedback
    compare_record "$feedback/results.json" "$PYTHON" -IB "$feedback/replay.py" \
        "$bin/weftlark-routine"
)

check_sim() {
    echo '== Simulation bindings and MuJoCo smoke tests =='
    : "${WEFTLARK_SIM_PYTHON:?Set WEFTLARK_SIM_PYTHON to a Python interpreter with MuJoCo}"
    cargo build --manifest-path crates/Cargo.toml --locked --release -p weftlark-replay
    # Rehearsal and the retained version use sibling readers even on a fresh target.
    cargo build --manifest-path examples/Cargo.toml --locked --release --features wire --example transition_lab
    cargo build --manifest-path crates/Cargo.toml --locked --release -p weftlark-wire \
        --bin weftlark-lock --bin weftlark-forecast --bin weftlark-learn
    sim_path=$(tools/build_sim.sh)
    PYTHONPATH="$sim_path${PYTHONPATH:+:$PYTHONPATH}" "$WEFTLARK_SIM_PYTHON" -B -m unittest \
        tests.native.embedded tests.native.monitor tests.native.discovery tests.native.peripherals
    "$WEFTLARK_SIM_PYTHON" -B -m examples.transition_lab --smoke
    "$WEFTLARK_SIM_PYTHON" -B -m tests.native.simulation "$bin/weftlark-replay"
    "$WEFTLARK_SIM_PYTHON" -B -m tests.native.rehearsal "$bin/weftlark-replay"
}

case ${1-default} in
    docs) check_docs ;;
    current) check_current ;;
    records) check_records ;;
    sim) check_sim ;;
    default)
        check_current
        check_records
        if [ -n "${WEFTLARK_SIM_PYTHON:-}" ]; then check_sim; fi
        ;;
esac
