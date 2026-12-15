#!/usr/bin/env bash
# Return the original status and propagate the first useful diagnostic to the record job.
set -euo pipefail
log=$(mktemp)
trap 'rm -f "$log"' EXIT
"$@" 2>&1 | tee "$log" || {
    status=${PIPESTATUS[0]}
    reason=$(sed -r 's/\x1B\[[0-9;]*[mK]//g' "$log" | grep -m1 -Ei 'fatal:|error:|CMake Error|undefined symbol|HTTP Error|Exception:|ErrorUpstream' || true)
    [[ -n "$reason" ]] || reason=$(tail -n 1 "$log")
    printf 'reason=%s\n' "${reason:0:550}" | tr -d '\r' >> "$GITHUB_OUTPUT"
    exit "$status"
}
