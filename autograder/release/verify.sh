#!/bin/sh
# Read-only health check for the delivered runtime. No inherited environment.
set -eu
SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec python3 "$SCRIPT_DIR/verify_runtime.py" "$@"
