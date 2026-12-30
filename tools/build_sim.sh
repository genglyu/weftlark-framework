#!/bin/sh
# The Python binding is a separate workspace. The no_std library and normal
# replay builds never need CPython, PyO3, Isaac Sim or MuJoCo.
set -eu
cd "$(dirname "$0")/.."
export PYO3_BUILD_EXTENSION_MODULE=1
out="${CARGO_TARGET_DIR:-$PWD/target}/python"
cargo build --locked --release --manifest-path bindings/python/Cargo.toml --target-dir "$out"
dest="$PWD/build/sim/exts/weftlark.sim"
mkdir -p "$dest/weftlark/sim"
cp -R bindings/kit/weftlark.sim/config bindings/kit/weftlark.sim/weftlark_kit "$dest/"
cp weftlark/__init__.py weftlark/lock.py "$dest/weftlark/"
cp weftlark/sim/__init__.py weftlark/sim/native.py weftlark/sim/residual.py \
    weftlark/sim/capability.py "$dest/weftlark/sim/"
cp tests/native/kit_check.py build/sim/
mkdir -p build/sim/examples/catch
cp examples/__init__.py build/sim/examples/
for module in __init__ bench policy judge kit_plant plan transfer
do
    cp "examples/catch/$module.py" build/sim/examples/catch/
done
# A live replay may still have the extension mapped. Publish a complete new
# inode so a concurrent rebuild never truncates a running simulator's library.
library="$dest/_weftlark.abi3.so"
if ! cmp -s "$out/release/lib_weftlark.so" "$library"; then
    staging=$(mktemp "$dest/.weftlark.XXXXXX")
    trap 'rm -f "$staging"' EXIT
    cp "$out/release/lib_weftlark.so" "$staging"
    chmod 755 "$staging"
    mv -f "$staging" "$library"
fi
printf '%s\n' "$dest"
