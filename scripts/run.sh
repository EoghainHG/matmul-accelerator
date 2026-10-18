#!/usr/bin/env bash
# Full librelane run from scratch using the nix shell.
# Usage: scripts/run.sh
set -e
cd "$(dirname "$0")/.."
nix-shell ~/librelane/shell.nix --run "librelane config.json"
