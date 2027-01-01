#!/bin/sh
# Build and run the offline two-skill example with an optional FTLC executable.
set -eu
root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
compiler=${FTLC:-ftlc}
if [ -z "${FTLC:-}" ] && ! command -v ftlc >/dev/null 2>&1; then
    compiler="$root/build/toolchain/bin/ftlc"
fi
if ! command -v "$compiler" >/dev/null 2>&1; then
    echo "Set FTLC to the path of an FTLC executable (tested with 0.5.4)." >&2
    exit 2
fi
out=$(mktemp -d "${TMPDIR:-/tmp}/weftlark-ftlc.XXXXXXXX")
trap 'rm -f -- "$out/demo"; rmdir -- "$out"' EXIT
trap 'exit 1' HUP INT TERM
"$compiler" -O0 --diagnostics-format=json "-I$root/cpp/include" \
    "$root/cpp/src/types.cpp" "$root/cpp/src/runtime.cpp" "$root/examples/cpp/skills.cpp" -o "$out/demo"
"$out/demo"
