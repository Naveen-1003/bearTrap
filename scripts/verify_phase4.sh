#!/usr/bin/env bash
# Phase 4 verification: unit tests + live profiler, MITRE, canaries, and auto-vaccination tests.
set -u
cd "$(dirname "$0")/.."
rc=0

echo "== Phase 4 unit tests (profiler, MITRE, canaries, vaccinator)"
docker run --rm -v "$PWD:/work:ro" -w /work --entrypoint python beartrap-backend:local scripts/tests/phase4_unit.py || rc=1

echo "== Phase 4 live stack tests"
docker compose exec -T backend python - < scripts/verify_phase4_live.py || rc=1

echo
[ "$rc" = 0 ] && echo "PHASE 4: ALL SUITES PASSED" || echo "PHASE 4: FAILURES (see above)"
exit "$rc"

