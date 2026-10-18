#!/usr/bin/env bash
# Show the run history table and generate the trend chart (run_trend.png).
# Usage: scripts/history.sh [runs/]
set -e
cd "$(dirname "$0")/.."

TARGET="${1:-runs/}"

# Find nix libstdc++ for matplotlib
LIBSTDCPP=$(find /nix/store -maxdepth 3 -name "libstdc++.so.6" 2>/dev/null \
            | grep "gcc-[0-9]" | head -1)
LIBSTDCPP_DIR=$(dirname "$LIBSTDCPP" 2>/dev/null || echo "")

LD_LIBRARY_PATH="$LIBSTDCPP_DIR" python3 scripts/librelane_optimizer.py \
  --history "$TARGET"
