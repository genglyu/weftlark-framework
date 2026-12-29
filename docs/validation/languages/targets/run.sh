#!/bin/sh
# The sysroot layout matches the Ubuntu packages listed in the accompanying report.
set -eu
src=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
root=$(CDPATH='' cd -- "$src/../../../.." && pwd)
prefix=${1:-/usr}
wasi="$prefix/lib/llvm-21/include/wasm32-wasi/c++/v1"
nd="$prefix/include/newlib"
cpp="$nd/c++/14.2.1"
mkdir -p "$root/build"
work=$(mktemp -d "$root/build/runtime-targets.XXXXXXXX")
echo "Results in $work"
cd "$work"
set -- -I"$root/include" -std=c++26 -O2 -nostdinc++ -ffreestanding -fno-exceptions \
  -fno-rtti -ffunction-sections -fdata-sections
for file in "$root/src/runtime.cpp" "$root/src/types.cpp" "$src/probe.cpp"
do
  name=$(basename "$file" .cpp)
  clang++ --target=wasm32-wasi --sysroot="$prefix" -isystem "$wasi" \
    '-D_LIBCPP_VERBOSE_ABORT(...)=__builtin_trap()' "$@" -c "$file" -o "$name.wasm.o"
  clang++ --target=arm-none-eabi -mcpu=cortex-m3 -mthumb -isystem "$cpp" \
    -isystem "$cpp/arm-none-eabi/thumb/v7-m/nofp" -isystem "$nd" "$@" \
    -c "$file" -o "$name.arm.o"
done
wasm-ld --no-entry --export=probe --gc-sections --strip-all ./*.wasm.o \
  -L"$prefix/lib/wasm32-wasi" -lc -o runtime.wasm
node "$src/check-probe.js"
clang --target=arm-none-eabi -mcpu=cortex-m3 -mthumb -std=c17 -ffreestanding \
  -fno-builtin -O2 -c "$src/support.c" -o support.arm.o
ld.lld --entry=probe -Ttext=0x10000 --gc-sections ./*.arm.o -o runtime.arm.elf
arm-none-eabi-size runtime.arm.elf
python3 -B "$src/emulate.py"
