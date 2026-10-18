#!/usr/bin/env bash
# Analyze the most recent run's metrics and print violations ranked by severity.
# Does NOT modify config.json or launch librelane.
# Usage: scripts/analyze.sh [runs/]
set -e
cd "$(dirname "$0")/.."

TARGET="${1:-runs/}"

if [ -d "$TARGET" ]; then
    python3 scripts/librelane_optimizer.py \
      --latest "$TARGET" \
      --config config.json \
      --no-charts
else
    python3 scripts/librelane_optimizer.py \
      --metrics "$TARGET" \
      --config config.json \
      --no-charts
fi
