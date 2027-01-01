#!/bin/sh
# Launch the optional workbench. No CMake build or device connection required.
set -eu
root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
if [ -z "${CLANG_REPL:-}" ]; then
    for name in clang-repl clang-repl-22 clang-repl-21 clang-repl-20 "$root/build/toolchain/usr/bin/clang-repl-21"
    do
        if command -v "$name" >/dev/null 2>&1; then
            CLANG_REPL=$name
            break
        fi
    done
fi
: "${CLANG_REPL:?Set CLANG_REPL to the path of clang-repl (tested with 21)}"
exec "$CLANG_REPL" "--Xcc=-std=c++${WEFTLARK_CXX_STANDARD:-26}" \
    --Xcc="-I$root/cpp/include" --Xcc="-I$root/cpp/tools" "$@"
