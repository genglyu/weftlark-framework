#!/bin/sh
# Replay a reviewed tool from source. No agent invocation, device or online account.
set -eu
cd "$(dirname "$0")/.."
python=${WEFTLARK_SIM_PYTHON:-python3}
python=$(command -v "$python")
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
cargo build --manifest-path crates/Cargo.toml --target-dir "${CARGO_TARGET_DIR:-target}" --locked --release -p weftlark-wire
tools/build_sim.sh
export MUJOCO_GL=${MUJOCO_GL:-egl}
export PYTHONPATH="$PWD/build/sim/exts/weftlark.sim"
"$python" -B -m unittest tests.native.embedded tests.test_harness
"$python" -B -m tests.native.authoring "$bin"

study() {
    "$python" -B -m examples.authoring.study "$sdkroot" "$lab" --bin "$bin" "$@"
}

reference="$PWD/examples/authoring/reference/shape.py"
expected=$(sha256sum "$reference" | cut -d' ' -f1)
replay_shaper() {
    (
        cd "$room"
        if [ -d library ]; then
            cmp "$reference" "library/$expected"
            cp "library/$expected" tools/shape.py
        else
            cp "$reference" tools/shape.py
        fi
        "$python" -I -B tools/shape.py
        "$python" -I -B deliver.py --tool shape.py --note modes.json > proposal.json
    )
}

for sdk in SharpaWave ShadowHand; do
    lab="$out/$sdk-lab"
    room="$out/$sdk-room"
    if [ "$sdk" = SharpaWave ]; then
        study prepare "$sdk" "$room"
    else
        study prepare "$sdk" "$room" --tool-from "$out/SharpaWave-lab"
    fi
    replay_shaper
    study practice --producer reference.replay < "$room/proposal.json"
    study review
    study restore
done
for sdk in SharpaWave ShadowHand; do
    "$python" -B -m examples.authoring.transfer "$sdkroot" "$out" "$sdk"
done

"$python" -B -m examples.authoring.calibration "$out" --bin "$bin" prepare
room="$out/combined-room"
cp examples/authoring/reference/combine.py "$room/tools/"
(
    cd "$room"
    "$python" -I -B tools/combine.py
    "$python" -I -B deliver.py --tool combine.py --note common.json > proposal.json
)
"$python" -B -m examples.authoring.calibration "$out" --bin "$bin" evaluate "$sdkroot" \
    --producer reference.replay < "$room/proposal.json"

redesign() {
    "$python" -B -m examples.authoring.reopen "$sdkroot" "$out" --bin "$bin" "$@"
}
redesign prepare
room="$out/redesign-room"
replay_shaper
redesign practice --producer reference.replay < "$room/proposal.json"
redesign review
"$python" -B -m examples.authoring.audit "$out" --bin "$bin" > "$out/results.json"
printf 'Verified offline records in %s/results.json\n' "$out"
