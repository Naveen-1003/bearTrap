#!/usr/bin/env bash
# Phase 5 verification: dossier, replay, metrics, breadcrumb, end-session, block, and defender auth.
set -u
cd "$(dirname "$0")/.."
rc=0

echo "== Phase 5 live stack tests"
docker compose exec -T backend python - < scripts/verify_phase5_live.py || rc=1

echo
[ "$rc" = 0 ] && echo "PHASE 5: ALL SUITES PASSED" || echo "PHASE 5: FAILURES (see above)"
exit "$rc"

