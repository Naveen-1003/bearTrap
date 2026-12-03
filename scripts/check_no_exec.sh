#!/bin/sh
# Containment guard (FINAL_PLAN.md section 5.1): attacker input must never reach an OS shell.
# Fails if the engine or decoy code contains process-spawning / dynamic-execution calls.
set -eu
cd "$(dirname "$0")/.."

PATTERN='subprocess|os\.system|os\.popen|os\.exec|os\.spawn|pty\.spawn|\beval[[:space:]]*\(|\bexec[[:space:]]*\(|__import__|importlib'

if grep -rnE "$PATTERN" backend decoy-container --include='*.py' --exclude-dir=tests; then
    echo "FAIL: forbidden call found above (see FINAL_PLAN.md section 5)" >&2
    exit 1
fi
echo "OK: no process-spawning or dynamic-execution calls in backend/ or decoy-container/"
