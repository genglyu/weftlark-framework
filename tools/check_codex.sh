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
camera=yes
for opt in "$@"; do
    case "$opt" in
        --loads) loads=yes ;;
        --stopping) stopping=yes ;;
        --no-camera) camera=no ;;
        *) echo "usage: $0 fresh-directory [--loads] [--stopping] [--no-camera]" >&2; exit 2 ;;
    esac
done
bin=${CARGO_TARGET_DIR:-target}/release
manifest="$PWD/examples/authoring/dex.sha256"
(cd "$sdkroot" && sha256sum -c "$manifest")
mkdir "$out"
out=$(cd "$out" && pwd)
cargo build --locked --release -p weftlark-wire
cargo build --locked --release -p weftlark-wire --example slide_memory
cargo test --locked --release -p weftlark-wire --example slide_memory
tools/build_sim.sh
export MUJOCO_GL=${MUJOCO_GL:-egl}
export PYTHONPATH="$PWD/build/sim/exts/weftlark.sim"
"$python" -B -m unittest tests.test_codex tests.test_harness \
    tests.native.codex_lab.Delivery tests.native.codex_lab.Practice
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
    for sdk in SharpaWave ShadowHand; do
        "$python" -B -m examples.codex_lab.stopping "$out/stopping" \
            --run "$sdk" --source "$sdkroot"
    done
    "$python" -B -m examples.codex_lab.stopping "$out/stopping" \
        --compare docs/validation/codex/stopping.json > "$out/stopping/results.json"
    printf 'Verified stopping decisions in %s/stopping/results.json\n' "$out"
    set -- "$@" --stopping "$out/stopping"
fi

"$python" -B -m examples.codex_lab.native "$bin/examples/slide_memory" "$@" \
    --compare docs/validation/codex/native.json > "$out/native.json"
printf 'Verified standalone Rust decisions in %s/native.json\n' "$out"
