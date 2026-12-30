#!/bin/sh
# Reproduce only from the reviewed programs. Never call a model or connect to hardware.
set -eu
cd "$(dirname "$0")/.."
out=${1:?Supply a fresh output directory, or use an existing archive with --review}
shift
python=$(command -v "${WEFTLARK_SIM_PYTHON:-python3}")
case "$python" in
    /*) ;;
    *) python="$PWD/$python" ;;
esac
review=no
windows=no
history=no
mixed=no
corroboration=no
latency=no
while [ "$#" -gt 0 ]; do
    case "$1" in
        --review) review=yes ;;
        --windows) windows=yes ;;
        --mixed) mixed=yes ;;
        --corroboration) mixed=yes; corroboration=yes ;;
        --latency) latency=yes ;;
        --history)
            history=yes
            prior=${2:?Previous stopping directory}
            pairs=${3:?Previous watch directory}
            blocks=${4:?Previous relearn directory}
            shift 3 ;;
        *) echo "usage: $0 directory [--review] [--windows] [--mixed] [--corroboration] [--latency] [--history stopping watch relearn]" >&2; exit 2 ;;
    esac
    shift
done
if [ "$review" = no ]; then
    sdkroot=${ROBOHARNESS_ROOT:?Set ROBOHARNESS_ROOT to the trusted offline checkout}
    manifest="$PWD/examples/authoring/dex.sha256"
    (cd "$sdkroot" && sha256sum -c "$manifest")
    mkdir "$out"
fi
out=$(cd "$out" && pwd)
export PYTHONPATH="$PWD/build/sim/exts/weftlark.sim"
export MUJOCO_GL=${MUJOCO_GL:-egl}
export OPENBLAS_NUM_THREADS=1
if [ "$review" = no ]; then tools/build_sim.sh; fi
"$python" -B -m unittest tests.native.guard tests.native.corroboration tests.native.relearn tests.test_codex
record=docs/validation/codex/guard
guard() {
    module=$1
    shift
    "$python" -B -m "examples.codex_lab.guard.$module" "$@"
}
verify_report() {
    filename=$1.json
    shift
    if [ "$review" = yes ]; then
        guard "$@" --compare "$record/$filename" > /dev/null
    else
        guard "$@" --compare "$record/$filename" > "$out/$filename"
    fi
    printf 'Verified %s\n' "$filename"
}
paired_test() {
    # SDK imports must run in fresh processes because both use the same module name.
    experiment=$1
    shift
    if [ "$review" = no ]; then
        mkdir "$out/$experiment"
        for sdk in SharpaWave ShadowHand; do
            guard "$experiment" "$out/$experiment" "$@" --source "$sdkroot" --sdk "$sdk"
        done
    fi
    verify_report "$experiment" "$experiment" "$out/$experiment" "$@"
}
if [ "$review" = no ]; then
    for sdk in SharpaWave ShadowHand; do
        guard first "$out" "$sdkroot" "$sdk"
    done
    for sdk in SharpaWave ShadowHand; do
        guard future "$out" "$sdkroot" "$sdk"
        guard active "$out" "$sdkroot" "$sdk"
    done
    guard summary "$out" --cpu > "$out/timing.json"
    guard inspection "$out" "$out/comparison.csv"
else
    guard inspection "$out"
fi
verify_report results summary "$out"
verify_report claims prediction "$out"
if [ "$windows" = yes ]; then
    if [ "$review" = no ]; then
        mkdir "$out/windows"
        for sdk in SharpaWave ShadowHand; do
            guard windows "$out/windows" "$sdkroot" "$sdk"
        done
    fi
    verify_report windows summary "$out" --windows "$out/windows"
fi
if [ "$mixed" = yes ]; then
    if [ "$review" = no ]; then
        mkdir "$out/mixed"
        for sdk in SharpaWave ShadowHand; do
            guard mixed "$out/mixed" --source "$sdkroot" --sdk "$sdk"
        done
    fi
    verify_report mixed mixed "$out/mixed" --primary "$out"
    paired_test deadline "$out"
    paired_test transient "$out"
    if [ "$corroboration" = yes ]; then
        paired_test corroboration "$out"
    fi
fi
if [ "$latency" = yes ]; then
    if [ "$review" = yes ]; then
        guard latency "$out"
    else
        guard latency "$out" > "$out/latency.json"
    fi
fi
if [ "$history" = yes ]; then
    verify_report probe probe "$prior" "$out"
    paired_test gentle "$prior" "$out"
    verify_report replay historical "$prior" "$pairs" "$blocks"
fi
