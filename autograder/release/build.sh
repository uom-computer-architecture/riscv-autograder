#!/bin/bash
# Build the pinned Ripes source out of tree, then run its native regressions.
# QT_ROOT must name an aqt-installed Qt 6.10.3 gcc_64 SDK.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
BUILD=${1:?usage: build.sh /absolute/build-directory}
: "${QT_ROOT:?Set QT_ROOT to Qt 6.10.3/gcc_64}"
test "$(uname -m)" = x86_64
. /etc/os-release
test "$ID:$VERSION_ID" = ubuntu:22.04
test "$($QT_ROOT/bin/qmake -query QT_VERSION)" = 6.10.3
EXPECTED=$(git -C "$ROOT" ls-tree HEAD autograder/ripes-src | awk '{print $3}')
test "$(git -C "$ROOT/autograder/ripes-src" rev-parse HEAD)" = "$EXPECTED"
git -C "$ROOT/autograder/ripes-src" diff --quiet HEAD
git -C "$ROOT/autograder/ripes-src" submodule status --recursive | grep -Eq '^[+-]' && {
    echo 'Ripes nested submodules are not at their pinned revisions' >&2; exit 1;
}
mkdir -p "$BUILD"
python3 "$ROOT/autograder/release/clone_source.py" "$ROOT/autograder/ripes-src" "${BUILD}-source"
cmake -S "${BUILD}-source" -B "$BUILD" -GNinja \
    -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_COMPILER=/usr/bin/g++-11 \
    -DCMAKE_MAKE_PROGRAM=/usr/bin/ninja \
    -DCMAKE_PREFIX_PATH="$QT_ROOT" -DRIPES_BUILD_TESTS=ON -DVSRTL_BUILD_TESTS=OFF
cmake --build "$BUILD" --target Ripes tst_assembler tst_expreval tst_instructionrequirement \
    --parallel "${BUILD_JOBS:-2}"
export QT_QPA_PLATFORM=offscreen LD_LIBRARY_PATH="$QT_ROOT/lib" QT_PLUGIN_PATH="$QT_ROOT/plugins"
for test in tst_assembler tst_expreval tst_instructionrequirement; do
    "$BUILD/test/$test"
done
