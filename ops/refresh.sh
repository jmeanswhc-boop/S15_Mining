#!/usr/bin/env bash
# Incremental, resumable refresh of data/sn15.duckdb from the public ORO API (<=1 req/s).
#   ops/refresh.sh                    # everything, unlimited
#   ops/refresh.sh --max-minutes 30   # any collect.py flag is passed through
#   ops/refresh.sh --stages meta,races,parse     # fast daily refresh (~2 min)
# Safe to interrupt and re-run: finished responses are cached; only new/changed data is fetched.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
mkdir -p logs data
exec 9>"$ROOT/data/.collect.lock"
if ! flock -n 9; then echo "another collect.py is already running (lock: data/.collect.lock)" >&2; exit 1; fi
LOG="logs/collect-$(date -u +%Y%m%dT%H%M%SZ).log"
echo "logging to $LOG"
exec "$ROOT/.venv/bin/python" -u "$ROOT/ops/collect.py" "$@" 2>&1 | tee "$LOG"
