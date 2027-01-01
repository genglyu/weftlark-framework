#!/bin/sh
# Offline only. Use the reviewed files from this checkout, never untrusted policies.
set -eu
cd "$(dirname "$0")/../../.."
mkdir -p build
D=docs/validation/task-recovery
L=examples/recovery_lab
OUT=$(mktemp -d build/recovery_review_XXXXXXXX)
V1=f1a94b995be6118d4b661651db9f786b60a580eacff6a224564393121e48fc6d
V2=49ac9040b8f92d0270ed73b066f7c1f6577bb6526dee212b2e4afcf2be2f301d
V3=3cdf7dde7bb2760e84f199dc1927d023b6288b93f38a5456969bd921cf9be718
PLAN=e22c111001f0599f15c252e0ed650138c3282b8507836c9bd636fea7c39b43c6
BIN=${CARGO_TARGET_DIR:-target}/release

cargo build --manifest-path crates/Cargo.toml --target-dir "${CARGO_TARGET_DIR:-target}" --locked --release --bin weftlark-recovery
cargo build --manifest-path examples/Cargo.toml --target-dir "${CARGO_TARGET_DIR:-target}" --locked --release --features wire --example recover_pick
python3 -B protocol/checks/test_recovery.py -- "$BIN/weftlark-recovery"
python3 -IB "$D/recover_pick_test.py" "$BIN/examples/recover_pick"

# Check the frozen inputs before executing the supplied candidates.
S=$(python3 -IB "$L/rescore.py" --v2-sha256 "$V2" --v3-sha256 "$V3" \
    --seeds 20261231 20270119 20270302)
A=$(python3 -IB "$L/bench.py" --run --policy-sha256 "$V1" \
    --diagnoses-sha256 99f6d1613aed7acf64be1db63407f43c0954bfcc4e78ca6576517d740a89daa5)
cmp "$A/public_feedback.json" "$L/public_feedback.json"
M=$(python3 -IB "$L/field.py" --generate)
F=$(python3 -IB "$L/field.py" --score --mapping "$M/mapping.json" \
    --responses "$L/field_responses.json" --diagnoses "$L/field_diagnoses.json" \
    --diagnoses-sha256 "$PLAN" --v3 "$L/policy_v3.py" --v3-sha256 "$V3")

python3 -B "$D/audit.py" "$A" --output "$OUT/first.json"
for seed in 20261231 20270119 20270302
do
    python3 -B "$D/audit.py" "$S/$seed" --output "$OUT/$seed.json"
done
python3 -B "$D/seed_summary.py" "20261231=$OUT/20261231.json" \
    "20270119=$OUT/20270119.json" "20270302=$OUT/20270302.json" --output "$OUT/seed_summary.json"
python3 -B "$D/limits.py" "$S" > "$OUT/limits.json"
python3 -B "$D/field_audit.py" --mapping "$M/mapping.json" --output "$OUT/field_audit.json"
python3 -B "$D/field_compare.py" "$F" --output "$OUT/field_compare.json"
P=$(python3 -B "$D/project.py" "$S/20270302" --output-parent "$OUT")
python3 -B "$D/crosscheck.py" "$P" --rust "$BIN/weftlark-recovery" --report "$OUT/projection.json"
G=$(python3 -IB "$D/gated.py" --source "$S/20270302" --picker "$BIN/examples/recover_pick" \
    --replay "$BIN/weftlark-recovery" --output "$OUT/gated.json")
printf '%s\n' "$A" "$S" "$M" "$F" "$P" "$G" > "$OUT/sources.txt"
python3 -IB "$D/verify.py" "$OUT"
printf 'Review directory %s\n' "$OUT"
