#!/usr/bin/env sh
# macOS / Linux: ./start.sh
set -e
cd "$(dirname "$0")"
exec python3 run.py "$@"
