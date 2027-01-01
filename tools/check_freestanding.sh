#!/bin/sh
# Link without std or a global allocator, then execute all paths with mock writes.
set -eu
cd "$(dirname "$0")/.."
out=${CARGO_TARGET_DIR:-target}
for target in wasm32-unknown-unknown thumbv7em-none-eabihf
do
    cargo build -p weftlark --lib --locked --release --target "$target" --target-dir "$out"
    lib="$out/$target/release/libweftlark.rlib"
    set -- --edition 2024 --target "$target" -C opt-level=3 -C overflow-checks=yes \
        -C panic=abort --extern "weftlark=$lib" tools/freestanding.rs
    case "$target" in
        wasm*) rustc "$@" --crate-type cdylib -o "$out/probe.wasm"
               node - "$out/probe.wasm" <<'JS'
const assert = require("node:assert/strict");
const mod = new WebAssembly.Module(require("node:fs").readFileSync(process.argv[2]));
assert.deepEqual(WebAssembly.Module.imports(mod), []);
const e = new WebAssembly.Instance(mod, {}).exports;
const expected=[1,0,0,3,64,52,2,32,20,4,19,41666667];
const order=Array.from(expected.keys());
for (const flag of [...order, ...order.reverse()]) assert.equal(e.probe(flag), expected[flag]);
console.log("WebAssembly: no imports, all", expected.length, "probes passed");
JS
               ;;
        thumb*) rustc "$@" -C link-arg=--entry=probe -C link-arg=-Ttext=0x10000 \
                    -o "$out/probe.elf"
                python3 -B tools/check_thumb.py "$out/probe.elf" ;;
    esac
done
