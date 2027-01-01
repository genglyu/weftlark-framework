#!/bin/sh
# Exercise the reviewed CLI output offline. No Codex installation or account needed.
set -eu
cd "$(dirname "$0")/.."
python=$(command -v "${WEFTLARK_SIM_PYTHON:-python3}")
case "$python" in
    /*) ;;
    *) python="$PWD/$python" ;;
esac
sdkroot=${ROBOHARNESS_ROOT:?Set ROBOHARNESS_ROOT to the trusted offline checkout}
out=${1:?Supply a fresh output directory}
shift
loads=no
stopping=no
watch=no
relearn=no
camera=yes
for opt in "$@"; do
    case "$opt" in
        --loads) loads=yes ;;
        --stopping) stopping=yes ;;
        --watch) stopping=yes; watch=yes ;;
        --relearn) stopping=yes; relearn=yes ;;
        --no-camera) camera=no ;;
        *) echo "usage: $0 fresh-directory [--loads] [--stopping] [--watch] [--relearn] [--no-camera]" >&2; exit 2 ;;
    esac
done
bin=${CARGO_TARGET_DIR:-target}/release
manifest="$PWD/examples/authoring/dex.sha256"
(cd "$sdkroot" && sha256sum -c "$manifest")
mkdir "$out"
out=$(cd "$out" && pwd)
cargo build --manifest-path crates/Cargo.toml --target-dir "${CARGO_TARGET_DIR:-target}" --locked --release -p weftlark-wire
cargo build --manifest-path examples/Cargo.toml --target-dir "${CARGO_TARGET_DIR:-target}" --locked --release --features wire --example slide_memory
cargo test --manifest-path examples/Cargo.toml --locked --release --features wire --example slide_memory
tools/build_sim.sh
export MUJOCO_GL=${MUJOCO_GL:-egl}
export PYTHONPATH="$PWD/build/sim/exts/weftlark.sim"
"$python" -B -m unittest tests.test_codex tests.test_harness \
    tests.native.codex_lab.Delivery tests.native.codex_lab.Practice tests.native.relearn
"$python" -B -m tests.native.slide_pipe "$bin/examples/slide_memory"
if [ "$camera" = yes ]; then
    "$python" -B -m unittest tests.native.codex_lab.Interrupts
    if [ -n "${WEFTLARK_ATTENTION_ARCHIVE:-}" ]; then
        "$python" -B -m examples.codex_lab.camera "$WEFTLARK_ATTENTION_ARCHIVE" \
            docs/validation/codex/camera.json --verify
    else
        "$python" -B -m examples.codex_lab.camera docs/validation/codex/camera.json --verify
    fi
    if [ -n "${WEFTLARK_CODEX_INTERRUPT_ARCHIVE:-}" ]; then
        "$python" -B -m examples.codex_lab.live_audit \
            --archive "$WEFTLARK_CODEX_INTERRUPT_ARCHIVE" --recorded-frames
    else
        "$python" -B -m examples.codex_lab.live_audit
    fi
else
    echo 'Camera experiments explicitly omitted.'
fi

study() {
    "$python" -B -m examples.authoring.study "$sdkroot" "$lab" --bin "$bin" "$@"
}

for sdk in SharpaWave ShadowHand; do
    lab="$out/$sdk-lab"
    room="$out/$sdk-room"
    study prepare "$sdk" "$room"
    "$python" -B -m examples.codex_lab.package "$room" --lab "$lab"
    study practice --producer reviewed.replay < "$room/proposal.json"
    study review
    study restore
done
for sdk in SharpaWave ShadowHand; do
    "$python" -B -m examples.authoring.transfer "$sdkroot" "$out" "$sdk"
done
"$python" -B -m examples.codex_lab.retune "$sdkroot" "$out"
"$python" -B -m examples.codex_lab.audit "$out" --bin "$bin" \
    --compare docs/validation/codex/results.json > "$out/results.json"
printf 'Verified offline Codex tool results in %s/results.json\n' "$out"

set -- --standard "$out"
if [ "$loads" = yes ]; then
    mkdir "$out/loads"
    for sdk in SharpaWave ShadowHand; do
        "$python" -B -m examples.codex_lab.loads "$sdkroot" "$out" "$out/loads" "$sdk"
    done
    "$python" -B -m examples.codex_lab.audit_loads "$out" "$out/loads" \
        --compare docs/validation/codex/loads.json > "$out/loads/results.json"
    printf 'Verified matched practice budgets in %s/loads/results.json\n' "$out"
    for sdk in SharpaWave ShadowHand; do
        "$python" -B -m examples.codex_lab.budget "$out" "$out/loads" \
            --run "$sdk" --source "$sdkroot"
    done
    "$python" -B -m examples.codex_lab.budget "$out" "$out/loads" \
        --compare docs/validation/codex/budget.json > "$out/loads/budget.json"
    printf 'Verified the separate budget analysis in %s/loads/budget.json\n' "$out"
    set -- "$@" --loads "$out/loads"
fi

if [ "$stopping" = yes ]; then
    mkdir "$out/stopping"
    prior=${WEFTLARK_CODEX_PRACTICE_ARCHIVE:-}
    if [ -z "$prior" ]; then
        prior="$out/stopping"
        for sdk in SharpaWave ShadowHand; do
            "$python" -B -m examples.codex_lab.stopping "$prior" \
                --run "$sdk" --source "$sdkroot"
        done
    else
        printf 'Rechecking prior practice and untouched holdout records in %s\n' "$prior"
    fi
    "$python" -B -m examples.codex_lab.stopping "$prior" \
        --compare docs/validation/codex/stopping.json > "$out/stopping/results.json"
    printf 'Verified stopping decisions in %s/stopping/results.json\n' "$out"
    set -- "$@" --stopping "$prior"
fi

if [ "$watch" = yes ]; then
    mkdir "$out/watch"
    for sdk in SharpaWave ShadowHand; do
        "$python" -B -m examples.codex_lab.watch "$prior" "$out/watch" \
            --run "$sdk" --source "$sdkroot" --binary "$bin/examples/slide_memory"
    done
    "$python" -B -m examples.codex_lab.audit_watch "$prior" "$out/watch" \
        --compare docs/validation/codex/watch.json > "$out/watch/results.json"
    printf 'Verified local warnings with fresh paired runs in %s/watch/results.json\n' "$out"
fi

if [ "$relearn" = yes ]; then
    mkdir "$out/relearn"
    for sdk in SharpaWave ShadowHand; do
        "$python" -B -m examples.codex_lab.relearn "$prior" "$out/relearn" \
            --run "$sdk" --source "$sdkroot"
    done
    "$python" -B -m examples.codex_lab.audit_relearn "$prior" "$out/relearn" \
        --compare docs/validation/codex/relearn.json > "$out/relearn/results.json"
    printf 'Verified the later tasks after practice in %s/relearn/results.json\n' "$out"
    mkdir "$out/versions"
    for sdk in SharpaWave ShadowHand; do
        "$python" -B -m examples.codex_lab.versions "$prior" "$out/relearn" "$out/versions" \
            --run "$sdk" --source "$sdkroot"
    done
    "$python" -B -m examples.codex_lab.versions "$prior" "$out/relearn" "$out/versions" \
        --compare docs/validation/codex/versions.json > "$out/versions/results.json"
    printf 'Verified selection and refusal in %s/versions/results.json\n' "$out"
    mkdir "$out/small_move"
    check_move() {
        "$python" -B -m examples.codex_lab.small_move "$prior" "$out/relearn" \
            "$out/versions" "$out/small_move" "$@"
    }
    for sdk in SharpaWave ShadowHand; do
        check_move --run "$sdk" --source "$sdkroot"
    done
    check_move --compare docs/validation/codex/small_move.json > "$out/small_move/results.json"
    printf 'Verified classification during a short move in %s/small_move/results.json\n' "$out"
fi

"$python" -B -m examples.codex_lab.native "$bin/examples/slide_memory" "$@" \
    --compare docs/validation/codex/native.json > "$out/native.json"
printf 'Verified standalone Rust decisions in %s/native.json\n' "$out"

set --
if [ "$watch" = yes ]; then
    set -- --watch "$out/watch"
fi
if [ "$relearn" = yes ]; then
    set -- "$@" --relearn "$out/relearn" --versions "$out/versions" --small-move "$out/small_move"
fi
if [ "$#" -gt 0 ]; then
    "$python" -B -m examples.codex_lab.native "$bin/examples/slide_memory" "$@" \
        --compare docs/validation/codex/additional.json > "$out/additional.json"
    printf 'Verified the additional table replays in %s/additional.json\n' "$out"
fi
