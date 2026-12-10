#!/bin/sh
# Print the native-runtime prerequisites for the selected Ubuntu release.
# Printing is deliberate: IT decides whether any packages need installing.
set -eu
version=${1:-$(. /etc/os-release; printf '%s' "$VERSION_ID")}
case "$version" in
    22.04) glib=libglib2.0-0 ;;
    24.04|26.04) glib=libglib2.0-0t64 ;;
    *) echo "Unsupported Ubuntu release: $version (tested: 22.04, 24.04, 26.04)" >&2; exit 1 ;;
esac
printf '%s\n' "python3 ca-certificates libgl1 libopengl0 libegl1 libglx0 $glib libdbus-1-3 libfontconfig1 libfreetype6 libxkbcommon0 libx11-6 libxcb1"
