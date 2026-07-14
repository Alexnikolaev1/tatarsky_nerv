#!/usr/bin/env bash
# Railway Cron Job / Worker: один прогон пайплайна
set -euo pipefail
export NERV_HOME="${NERV_HOME:-/data}"
export NERV_ENV="${NERV_ENV:-production}"
mkdir -p "$NERV_HOME/data" "$NERV_HOME/output" "$NERV_HOME/logs"
exec python scheduler.py --once --config "${NERV_CONFIG:-config/config.yaml}"
