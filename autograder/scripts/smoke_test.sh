#!/bin/bash
# Runs the grading harness against every sample submission of every exercise,
# inside the actual Jobe image (so it uses the exact same ripes-cli / python
# environment a real Jobe job would), without needing Moodle up at all.
#
# This is also the loop a TA uses when authoring a lab: edit
# exercises/<exercise>/question.json and reference.s, run this, and check the
# reference produces the outputs you expect before creating the Moodle question.
# What you see here is byte-for-byte what CodeRunner will put in the Expected
# output column when you tick "Validate on save".
#
# Exercises and samples are DISCOVERED, not listed: every directory under
# exercises/ is run with its reference.s and then with each of its samples/*.s.
# Adding an exercise therefore needs no edit to this script.
#
# Nothing lab-specific is baked into the image -- the lab is passed in on the
# command line, exactly as CodeRunner passes it in the request. Only the harness
# is mounted, standing in for the support files CodeRunner uploads into the
# job's working directory.
#
# Prereqs: the ripes-cli and Jobe images built (see container/Dockerfile.ripes
# and container/Dockerfile.jobe). Override the tag with JOBE_IMAGE=... if yours
# differs. Pass a name fragment to run a subset:
#
#     ./scripts/smoke_test.sh            # everything
#     ./scripts/smoke_test.sh demo_memory   # one synthetic fixture
set -euo pipefail

cd "$(dirname "$0")/.."

JOBE_IMAGE="${JOBE_IMAGE:-riscv-jobe:8e5c6aa}"
FILTER="${1:-}"

run_case() {
  local lab="$1" student="$2"
  echo "--- ${lab}: ${student} ---"
  MSYS_NO_PATHCONV=1 docker run --rm \
    -v "$(pwd)/harness:/opt/harness:ro" \
    -v "$(pwd)/exercises/${lab}:/lab:ro" \
    "${JOBE_IMAGE}" \
    python3 /opt/harness/runner.py \
      --student "/lab/${student}" \
      --job /lab/question.json
  echo
}

for dir in exercises/*/; do
  lab="$(basename "$dir")"
  [ -n "$FILTER" ] && [[ "$lab" != *"$FILTER"* ]] && continue

  echo "############ ${lab} ############"

  # The reference first: what it prints IS the Expected output column.
  run_case "$lab" "reference.s"

  # Then every deliberately good / wrong / hardcoded submission beside it.
  for sample in "${dir}samples/"*.s; do
    [ -e "$sample" ] || continue
    run_case "$lab" "samples/$(basename "$sample")"
  done
done
