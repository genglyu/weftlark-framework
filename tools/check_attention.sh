#!/bin/sh
# Run the free-running visual benchmark in a fresh archive. No SDK or device.
set -eu
cd "$(dirname "$0")/.."
python=${WEFTLARK_SIM_PYTHON:-python3}
out=${1:?Supply a fresh output directory}
tools/build_sim.sh
export MUJOCO_GL=${MUJOCO_GL:-egl}
export PYTHONPATH="$PWD/build/sim/exts/weftlark.sim"
"$python" -B -m unittest tests.native.embedded tests.native.monitor tests.native.attention
"$python" -B -m examples.attention.study "$out"
"$python" -B -m examples.attention.audit "$out" \
    --compare docs/validation/attention/results.json > "$out/results.json"
printf 'Verified the visual interruption study in %s/results.json\n' "$out"
