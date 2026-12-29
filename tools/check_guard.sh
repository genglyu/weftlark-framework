#!/bin/sh
# Reproduce only from the reviewed programs. Never call a model or connect to hardware.
set -eu
cd "$(dirname "$0")/.."
out=${1:?Supply a fresh output directory}
shift
python=$(command -v "${WEFTLARK_SIM_PYTHON:-python3}")
case "$python" in
    /*) ;;
    *) python="$PWD/$python" ;;
esac
sdkroot=${ROBOHARNESS_ROOT:?Set ROBOHARNESS_ROOT to the trusted offline checkout}
windows=no
history=no
mixed=no
latency=no
while [ "$#" -gt 0 ]; do
    case "$1" in
        --windows) windows=yes ;;
        --mixed) mixed=yes ;;
        --latency) latency=yes ;;
        --history)
            history=yes
            prior=${2:?Previous stopping directory}
            pairs=${3:?Previous watch directory}
            blocks=${4:?Previous relearn directory}
            shift 3 ;;
        *) echo "usage: $0 fresh-directory [--windows] [--mixed] [--latency] [--history stopping watch relearn]" >&2; exit 2 ;;
    esac
    shift
done
manifest="$PWD/examples/authoring/dex.sha256"
(cd "$sdkroot" && sha256sum -c "$manifest")
mkdir "$out"
out=$(cd "$out" && pwd)
export PYTHONPATH="$PWD/build/sim/exts/weftlark.sim"
export MUJOCO_GL=${MUJOCO_GL:-egl}
export OPENBLAS_NUM_THREADS=1
tools/build_sim.sh
"$python" -B -m unittest tests.native.guard tests.native.relearn tests.test_codex
record=docs/validation/codex/guard
guard() {
    module=$1
    shift
    "$python" -B -m "examples.codex_lab.guard.$module" "$@"
}
for sdk in SharpaWave ShadowHand; do
    guard first "$out" "$sdkroot" "$sdk"
done
for sdk in SharpaWave ShadowHand; do
    guard future "$out" "$sdkroot" "$sdk"
    guard active "$out" "$sdkroot" "$sdk"
done
guard summary "$out" --compare "$record/results.json" > "$out/results.json"
guard summary "$out" --cpu > "$out/timing.json"
guard prediction "$out" --compare "$record/claims.json" > "$out/claims.json"
printf 'Verified active interventions, paired controls and practice in %s\n' "$out"
if [ "$windows" = yes ]; then
    mkdir "$out/windows"
    for sdk in SharpaWave ShadowHand; do
        guard windows "$out/windows" "$sdkroot" "$sdk"
    done
    guard summary "$out" --windows "$out/windows" \
        --compare "$record/windows.json" > "$out/windows.json"
    printf 'Verified fixed-time handovers in %s/windows.json\n' "$out"
fi
if [ "$mixed" = yes ]; then
    mkdir "$out/mixed"
    for sdk in SharpaWave ShadowHand; do
        guard mixed "$out/mixed" --source "$sdkroot" --sdk "$sdk"
    done
    guard mixed "$out/mixed" --primary "$out" \
        --compare "$record/mixed.json" > "$out/mixed.json"
    printf 'Verified stress cases in %s/mixed.json\n' "$out"
fi
if [ "$latency" = yes ]; then
    guard latency "$out" > "$out/latency.json"
    printf 'Local elapsed times are in %s/latency.json\n' "$out"
fi
if [ "$history" = yes ]; then
    guard probe "$prior" "$out" --compare "$record/probe.json" > "$out/probe.json"
    guard historical "$prior" "$pairs" "$blocks" \
        --compare "$record/replay.json" > "$out/replay.json"
    printf 'Verified prior observations and diagnostic scans in %s\n' "$out"
fi
