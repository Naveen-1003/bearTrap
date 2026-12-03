#!/usr/bin/env bash
# Design-review screenshots of both UIs, populated by driving the real bait chain. Run from WSL with the stack up:
#   bash scripts/capture_ui.sh      -> scripts/browser/review/*.png
set -u
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
IMAGE="${PLAYWRIGHT_IMAGE:-mcr.microsoft.com/playwright/python:v1.49.0-jammy}"
mkdir -p scripts/browser/review
rm -f scripts/browser/review/*.png
docker run --rm --network host --ipc=host \
    -e DASH_TOKEN="$DASH_TOKEN" \
    -e PUB_URL="http://127.0.0.1:${PUBLIC_PORT:-8080}" \
    -e DASH_URL="http://127.0.0.1:${DASHBOARD_PORT:-8081}" \
    -v "$PWD/scripts/browser:/work" \
    "$IMAGE" sh -c "pip install -q --disable-pip-version-check playwright==1.49.0 && python /work/capture_ui.py"
