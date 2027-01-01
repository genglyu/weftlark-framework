#!/bin/sh
# Compare the candidate programs against the frozen simulation, then verify
# each recorded admission without invoking the author or simulator again.
set -eu
cd "$(dirname "$0")/../../.."
: "${PYTHON:=python3}"
D=docs/validation/recovery-revision
mkdir -p build
LOG=$(mktemp build/revision-replay-XXXXXXXX)
"$PYTHON" -IB "$D/reproduce.py" > "$LOG" || { cat "$LOG"; exit 1; }
cat "$LOG"
RUN=$(head -n 1 "$LOG")
"$PYTHON" -IB "$D/verify_admission.py" "$RUN"
"$PYTHON" -IB "$D/reach_bound.py"
"$PYTHON" -IB "$D/swap_reading.py" "$RUN"
