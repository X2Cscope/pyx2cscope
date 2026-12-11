#!/bin/sh
# Build the simulated device for every supported X2Cscope library version.
#
#   sh tests/firmware_sim/build_all.sh <X2Cscope library git repo> <output dir> [refs...]
#
# Default refs: the supported releases, the release candidate with scope streaming and develop. Then run
#   X2CSCOPE_SIM_DIR=<output dir> pytest tests/test_firmware_compat.py
set -e
repo=$1
out=$2
shift 2
refs=${*:-"v2.1 v3.0 v3.1 v3.2 v3.3-rc1 origin/develop"}
here=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
mkdir -p "$out"
for ref in $refs; do
    name=$(echo "$ref" | sed 's|^origin/||' | tr '/' '_')
    rm -rf "$work/lib" && mkdir "$work/lib"
    git -C "$repo" archive "$ref" | tar -x -C "$work/lib"
    sh "$here/build_sim.sh" "$work/lib" "$out/sim_$name"
done
rm -rf "$work"
