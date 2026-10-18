#!/usr/bin/env bash
# Open the most recent run's GDS layout in KLayout via the nix shell.
# Usage: ./lastrun.sh
set -e
cd "$(dirname "$0")"
nix-shell ~/librelane/shell.nix --run "librelane --last-run --flow openinklayout config.json"