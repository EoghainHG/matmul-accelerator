#!/usr/bin/env bash
# Generate timing and signal-integrity charts for the most recent run.
# Outputs: corner_timing.png, slew_cap.png, run_trend.png
#
# Requires matplotlib/numpy, which need libstdc++ from the nix store.
# This script finds it automatically — no manual nix shell needed.
# Usage: scripts/charts.sh [runs/]
set -e
cd "$(dirname "$0")/.."

TARGET="${1:-runs/}"

# Find a nix-provided libstdc++.so.6 (needed by numpy C extensions)
LIBSTDCPP=$(find /nix/store -maxdepth 3 -name "libstdc++.so.6" 2>/dev/null \
            | grep "gcc-[0-9]" | head -1)
if [ -z "$LIBSTDCPP" ]; then
    echo "Warning: could not find libstdc++.so.6 in nix store. Charts may fail."
    LIBSTDCPP_DIR=""
else
    LIBSTDCPP_DIR=$(dirname "$LIBSTDCPP")
fi

if [ -d "$TARGET" ]; then
    LD_LIBRARY_PATH="$LIBSTDCPP_DIR" python3 scripts/librelane_optimizer.py \
      --latest "$TARGET" \
      --config config.json \
      --history "$TARGET"
else
    LD_LIBRARY_PATH="$LIBSTDCPP_DIR" python3 scripts/librelane_optimizer.py \
      --metrics "$TARGET" \
      --config config.json \
      --history "$(dirname "$(dirname "$(dirname "$TARGET")")")"
fi

echo ""
echo "Charts saved to:"
ls -lh ./*.png 2>/dev/null || echo "  (none found)"
