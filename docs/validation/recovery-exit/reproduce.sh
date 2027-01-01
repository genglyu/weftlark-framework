#!/bin/sh
# Only the original simulator and offline replays. Run from any directory.
set -eu
cd "$(dirname "$0")/../../.."
: "${PYTHON:=python3}"
D=docs/validation/recovery-exit
mkdir -p build
LOG=$(mktemp build/exit-review-XXXXXXXX)
"$PYTHON" -IB "$D/score_exit.py" > "$LOG" || { cat "$LOG"; exit 1; }
cat "$LOG"
RUN=$(head -n 1 "$LOG")
"$PYTHON" -IB "$D/check_readings.py" "$RUN"
"$PYTHON" -IB "$D/pair_exit.py" "$RUN"
"$PYTHON" -IB "$D/route.py" "$RUN"
"$PYTHON" -IB "$D/verify_exit.py" "$RUN"
"$PYTHON" -IB "$D/budget.py"
"$PYTHON" -IB "$D/rounding.py" "$RUN"
