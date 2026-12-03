#!/usr/bin/env bash
# Headless-browser end-to-end test of the portal and dashboard UIs (Playwright + Chromium in a throwaway container).
# Run from WSL with the stack up:   bash scripts/verify_browser.sh
# Screenshots: scripts/browser/screenshots/
set -u
cd "$(dirname "$0")/.."
# shellcheck disable=SC1091
set -a; . ./.env; set +a

IMAGE="${PLAYWRIGHT_IMAGE:-mcr.microsoft.com/playwright/python:v1.49.0-jammy}"
mkdir -p scripts/browser/screenshots
rm -f scripts/browser/screenshots/*.png

# --network host: the published ports (8080 attacker, 8081 defender on 127.0.0.1) are reachable on 127.0.0.1.
docker run --rm --network host --ipc=host \
    -e DASH_TOKEN="$DASH_TOKEN" \
    -e PUB_URL="http://127.0.0.1:${PUBLIC_PORT:-8080}" \
    -e DASH_URL="http://127.0.0.1:${DASHBOARD_PORT:-8081}" \
    -v "$PWD/scripts/browser:/work" \
    "$IMAGE" sh -c "pip install -q --disable-pip-version-check playwright==1.49.0 && python /work/browser_test.py"
