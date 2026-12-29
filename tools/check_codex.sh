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
bin=${CARGO_TARGET_DIR:-target}/release
manifest="$PWD/examples/authoring/dex.sha256"
(cd "$sdkroot" && sha256sum -c "$manifest")
mkdir "$out"
out=$(cd "$out" && pwd)
cargo build --locked --release -p weftlark-wire
tools/build_sim.sh
export MUJOCO_GL=${MUJOCO_GL:-egl}
export PYTHONPATH="$PWD/build/sim/exts/weftlark.sim"
"$python" -B -m unittest tests.test_codex tests.native.codex_lab
"$python" -B -m examples.codex_lab.camera docs/validation/codex/camera.json --verify
"$python" -B -m examples.codex_lab.live_audit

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
