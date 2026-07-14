#!/usr/bin/env bash
# Railway web service entrypoint
set -euo pipefail
export HOST="${HOST:-0.0.0.0}"
export NERV_HOME="${NERV_HOME:-/data}"
export NERV_ENV="${NERV_ENV:-production}"
mkdir -p "$NERV_HOME/data" "$NERV_HOME/output" "$NERV_HOME/logs"
exec python board_server.py --no-open --host "$HOST" --port "${PORT:-8080}"
