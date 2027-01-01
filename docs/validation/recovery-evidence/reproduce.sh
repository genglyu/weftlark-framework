#!/bin/sh
# Run from a checkout with the pinned protocol submodule. No devices.
set -eu
cd "$(dirname "$0")/../../.."
: "${PYTHON:=python3}"
D=docs/validation/recovery-evidence
BIN=${CARGO_TARGET_DIR:-target}/release
PICKER="$BIN/examples/recover_evidence"
mkdir -p build
OUT=$(mktemp -d build/evidence_review_XXXXXXXX)
echo "Review directory: $OUT"
cargo build --manifest-path crates/Cargo.toml --target-dir "${CARGO_TARGET_DIR:-target}" --locked --release -p weftlark-wire --bin weftlark-recovery
cargo build --manifest-path examples/Cargo.toml --target-dir "${CARGO_TARGET_DIR:-target}" --locked --release --features wire --example recover_evidence
"$PYTHON" -IB "$D/test_evidence.py" "$PICKER"
"$PYTHON" -IB "$D/twins.py" --output "$OUT/twins.json"
"$PYTHON" -IB "$D/twins_check.py" --rust "$PICKER" --output "$OUT/twins_check.json"
RUN=$("$PYTHON" -IB "$D/study.py" --run --picker "$PICKER" \
    --replay "$BIN/weftlark-recovery" --output "$OUT/results_corrected.json")
echo "Evidence records: $RUN"
"$PYTHON" -IB "$D/audit.py" "$RUN"
BASE=$("$PYTHON" -IB "$D/baseline.py" --run --results "$OUT/results_corrected.json" \
    --output "$OUT/baseline.json")
echo "Baseline records: $BASE"
"$PYTHON" -IB "$D/prefix.py" "$RUN" "$BASE" > "$OUT/prefix.json"
"$PYTHON" -IB - "$D" "$OUT" <<'PY'
import json
from pathlib import Path
import sys

def stable(path):
    data = json.loads(path.read_text())
    if path.name == "results_corrected.json":
        # Executable hashes vary across builds. Compare the recorded decisions.
        for k in ("records", "picker_sha256", "replay_sha256"):
            data.pop(k)
    if path.name == "baseline.json":
        # The baseline raw file includes elapsed times. Compare all aggregates
        # and the individual IDs of successes lost or gained.
        for k in ("records", "records_sha256"):
            data.pop(k)
    return data

for name in ("twins.json", "twins_check.json", "results_corrected.json", "baseline.json", "prefix.json"):
    if stable(Path(sys.argv[1]) / name) != stable(Path(sys.argv[2]) / name):
        raise SystemExit(f"{name} differs from the archived run")
    print(f"{name} OK")
PY
