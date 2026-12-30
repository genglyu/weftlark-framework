#!/bin/sh
# Headless MuJoCo runs in a new archive. The reviewer needs only Python.
set -eu
cd "$(dirname "$0")/.."
: "${PYTHON:=python3}"
if [ "${1:-}" = "--review" ] && [ "$#" = 2 ]; then
    exec "$PYTHON" -B -m examples.peripherals.audit "$2"
fi
if [ "$#" != 0 ]; then
    echo 'Usage: tools/check_peripherals.sh [--review <run-directory>]' >&2
    exit 2
fi

: "${WEFTLARK_SIM_PYTHON:=$PYTHON}"
extension=$(tools/build_sim.sh)
out=$(mktemp -d build/peripherals.XXXXXXXX)
echo "Study directory $out"
export OPENBLAS_NUM_THREADS=1
for batch in first repeat; do
    PYTHONPATH="$extension${PYTHONPATH:+:$PYTHONPATH}" \
        "$WEFTLARK_SIM_PYTHON" -B -m examples.peripherals.study "$out/$batch"
done
"$PYTHON" -B -m examples.peripherals.report "$out/first" "$out/repeat" --out "$out/tables"
echo "Audited results $out/tables"
