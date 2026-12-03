#!/usr/bin/env bash
# Phase 2 hardening checks (defender auth, WebSocket/rate limits, surrogate crash, fingerprints, hub). Run from WSL:
#   bash scripts/verify_phase2_hardening.sh
cd "$(dirname "$0")/.."
docker compose exec -T backend python - < scripts/verify_phase2_hardening.py
