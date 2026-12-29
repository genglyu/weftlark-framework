#!/bin/sh
# Fresh synthetic camera experiments with a previously reviewed RoboHarness checkout.
set -eu
cd "$(dirname "$0")/.."
python=${WEFTLARK_SIM_PYTHON:-python3}
sdkroot=${ROBOHARNESS_ROOT:?Set ROBOHARNESS_ROOT to the trusted offline checkout}
out=${1:?Supply a fresh output directory}
manifest="$PWD/examples/authoring/dex.sha256"
(cd "$sdkroot" && sha256sum -c "$manifest")
tools/build_sim.sh
export MUJOCO_GL=${MUJOCO_GL:-egl}
export PYTHONPATH="$PWD/build/sim/exts/weftlark.sim"
"$python" -B -m unittest tests.test_harness tests.test_visual
"$python" -B -m examples.visual.study "$sdkroot" "$out"
"$python" -B -m examples.visual.audit "$out" \
    --compare docs/validation/visual/results.json > "$out/results.json"
printf 'Checked the rendered views, proposals, effects and outcomes in %s/results.json\n' "$out"
