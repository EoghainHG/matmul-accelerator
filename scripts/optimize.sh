#!/usr/bin/env bash
# Analyze the most recent run, apply config fixes, and relaunch librelane via nix shell.
# The optimizer determines the correct resume step automatically.
# Usage: scripts/optimize.sh [runs/]
set -e
cd "$(dirname "$0")/.."

TARGET="${1:-runs/}"

if [ -d "$TARGET" ]; then
    python3 scripts/librelane_optimizer.py \
      --latest "$TARGET" \
      --config config.json \
      --run \
      --no-charts
else
    python3 scripts/librelane_optimizer.py \
      --metrics "$TARGET" \
      --config config.json \
      --run \
      --no-charts
fi
