#!/bin/sh
# Run the user's already configured local image without a network or any device driver service.
set -eu
cd "$(dirname "$0")/.."
: "${ACCEPT_EULA:?Configure your Isaac Sim license first}"
: "${OMNI_KIT_ACCEPT_EULA:?Configure your Kit license first}"
image=${WEFTLARK_ISAAC_IMAGE:-nvcr.io/nvidia/isaac-sim:6.3.0}
docker image inspect --format '{{.Id}}' "$image"
tools/build_sim.sh
study=
if [ "${1:-}" = --catch ]; then
    study=${2:?Provide the catch study directory}
    PYTHONPATH="$PWD/build/sim/exts/weftlark.sim" python3 -B -m examples.catch.transfer "$2" build/sim/candidate.json
    set -- --catch
fi
log=$(mktemp "$PWD/build/kit-XXXXXXXX.log")
printf 'Kit log %s\n' "$log"
code=0
docker run --rm --pull=never --network none --gpus "device=${WEFTLARK_SIM_GPU:-0}" \
    --shm-size=512m --cpus=4 --memory=6g \
    -e NVIDIA_DRIVER_CAPABILITIES=compute,utility -e ACCEPT_EULA -e OMNI_KIT_ACCEPT_EULA \
    -e PRIVACY_CONSENT=N -e OMNI_CLIENT_DISABLE_HUB=1 -e OMP_NUM_THREADS=1 \
    -e OPENBLAS_NUM_THREADS=1 -e PYTHONUNBUFFERED=1 -e PYTHONDONTWRITEBYTECODE=1 \
    -v "$PWD/build/sim:/weft:ro" --entrypoint ./python.sh "$image" --no-ros-env /weft/kit_check.py "$@" >"$log" 2>&1 || code=$?
# Some Kit versions exit from app.shutdown(), superseding Python exceptions.
if [ "$code" -ne 0 ] || ! grep -q '^WEFTLARK .*"done": true' "$log"; then
    grep -v '^WEFTLARK_TRACE ' "$log" | tail -n 45 >&2
    exit 1
fi
grep '^WEFTLARK ' "$log"
if [ -n "$study" ]; then
    python3 -B -m examples.catch.audit "$study" --kit-log "$log" --comparison "${log%.log}-comparison.csv"
fi
