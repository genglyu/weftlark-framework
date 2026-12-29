#!/bin/sh
# Optional Linux experiment, run in a fresh output directory with prepared toolchains.
set -eu
src=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
root=$(CDPATH='' cd -- "$src/../../.." && pwd)
batch=$(CDPATH='' cd -- "${1:?provide the full dual-engine rail batch directory}" && pwd)
mkdir -p "$root/build"
work=$(mktemp -d "$root/build/rail-languages.XXXXXXXX")
echo "Results in $work"
cd "$work"
PYTHONPATH="$root" python3 -B "$src/extract.py" "$batch"

clang++ -std=c++26 -O3 -fPIC -fno-exceptions -fno-rtti -shared "$src/rail.cpp" -o libcpp.so
clang++ -std=c++26 -O3 -fno-exceptions -fno-rtti --target=wasm32-unknown-unknown \
  -nostdlib -Wl,--no-entry,--export=rail_run,--export=rail_tick "$src/rail.cpp" -o cpp.wasm

(
  cd "$src/rust"
  export CARGO_TARGET_DIR="$work/target"
  cargo test --locked --offline
  cargo build --locked --offline --release
  cargo build --locked --offline --release --target wasm32-unknown-unknown
)
cp target/release/librailrust.so librust.so
cp target/wasm32-unknown-unknown/release/railrust.wasm rust.wasm

(
  cd "$src/blood"
  blood check --frozen --offline
  blood test --frozen --offline
  blood build . --release --opt 3 --offline --frozen --emit cdylib \
    --emit-header "$work/blood.h" -o "$work/libblood.so"
  blood build . --release --opt 3 --offline --frozen --emit cdylib \
    --target wasm32-unknown-unknown -o "$work/blood.wasm"
)

node "$src/wasm.js" cpp.wasm rust.wasm blood.wasm
python3 -B "$src/measure.py"
