#!/usr/bin/env bash
# Run an agent through the Docker local runner (practice world) on >=10 fixed seeds and report
# mean, worst case and inference cost per task.  Docker runner only: downloaded agents never run on the host.
#
#   ops/local_test.sh --agent agents/baselines/reference.py --label ref
#   ops/local_test.sh --agent agents/icdi/agent.py --label icdi-v1 --yes      # --yes = the user approved the spend
#
# Options
#   --agent FILE      agent under $ROOT/agents/ (mounted read-only into the runner)
#   --label NAME      run label; results go to logs/local/<label>-<UTC timestamp>/
#   --seeds "a b c"   default: 101..110 (use the SAME seeds for baseline and candidate)
#   --problems K      tasks sampled per seed from the 30-task practice world (default 10)
#   --est-cost T      expected USD per task for the spend guard (default: last measured, else 0.06)
#   --max-usd X       spend guard: refuse to start above X unless --yes (default 2.00)
#   --model M         SANDBOX_MODEL for the reference agent only (custom agents choose in code)
#   --yes             skip the guard (only after the user has approved the estimate)
#   --dry-run         print the plan and estimate, run nothing
#   --smoke           allow < 10 seeds (plumbing check only; never evidence for the submit gate)
# Prereqs: images built (docker compose build test test-proxy test-search-server sandbox), and
# OPENROUTER_API_KEY set in oro/.env by the user.  Nothing here reads or prints .env.
# Exit 6 = another local test is running (runner lock).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export ORO_ROOT="$ROOT"
AGENT=""; LABEL=""; SEEDS="101 102 103 104 105 106 107 108 109 110"; PROBLEMS=10
MAXUSD="2.00"; EST=""; YES=0; DRY=0; MODEL=""; SMOKE=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --agent) AGENT="$2"; shift 2;;
    --label) LABEL="$2"; shift 2;;
    --seeds) SEEDS="$2"; shift 2;;
    --problems) PROBLEMS="$2"; shift 2;;
    --est-cost) EST="$2"; shift 2;;
    --max-usd) MAXUSD="$2"; shift 2;;
    --model) MODEL="$2"; shift 2;;
    --yes) YES=1; shift;;
    --dry-run) DRY=1; shift;;
    --smoke) SMOKE=1; shift;;   # plumbing check only: 1 seed allowed, result never used for a gate
    -h|--help) sed -n '2,21p' "$0"; exit 0;;
    *) echo "unknown option $1" >&2; exit 2;;
  esac
done
[[ -n "$AGENT" && -n "$LABEL" ]] || { echo "need --agent and --label" >&2; exit 2; }
AGENT_ABS="$(readlink -f "$AGENT")"
case "$AGENT_ABS" in "$ROOT"/agents/*) ;; *) echo "agent must live under $ROOT/agents/ (got $AGENT_ABS)" >&2; exit 2;; esac
[[ -f "$AGENT_ABS" ]] || { echo "no such agent file: $AGENT" >&2; exit 2; }
read -r -a SEED_ARR <<< "$SEEDS"
(( SMOKE == 1 || ${#SEED_ARR[@]} >= 10 )) || { echo "use >= 10 seeds (got ${#SEED_ARR[@]})" >&2; exit 2; }
PY="$ROOT/.venv/bin/python"

# ONE runner at a time (Claude Code and Codex share this machine): two runs share one compose project, so the first
# one's `down` would kill the other, and two spend checks could each pass and together exceed the cap.
mkdir -p "$ROOT/logs/local"
exec 8>"$ROOT/logs/local/.runner.lock"
if ! flock -n 8; then
  echo "another local test holds logs/local/.runner.lock: $(cat "$ROOT/logs/local/.runner.holder" 2>/dev/null)" >&2
  echo "wait for it to finish (see harness/STATUS.md) instead of starting a second run" >&2; exit 6
fi
echo "pid $$ label $LABEL agent $AGENT since $(date -u +%H:%MZ)" > "$ROOT/logs/local/.runner.holder"

echo "== static check =="
"$PY" "$ROOT/ops/static_check.py" "$AGENT_ABS" || { echo "static check failed; not running" >&2; exit 4; }

# spend guard ------------------------------------------------------------------------------
if [[ -z "$EST" ]]; then
  EST="$("$PY" - <<PYEOF
import json, pathlib
p = pathlib.Path("$ROOT/logs/local/cost_per_task.json")
print(json.loads(p.read_text())["usd_per_task"] if p.exists() else 0.06)
PYEOF
)"
fi
N_TASKS=$(( ${#SEED_ARR[@]} * PROBLEMS ))
TOTAL="$("$PY" -c "print(f'{$N_TASKS * $EST:.2f}')")"
echo "plan: ${#SEED_ARR[@]} seeds x $PROBLEMS tasks = $N_TASKS episodes; est. \$$EST/task => ~\$$TOTAL (guard \$$MAXUSD)"
if "$PY" -c "import sys; sys.exit(0 if $TOTAL > $MAXUSD else 1)"; then
  if [[ $YES -ne 1 ]]; then
    echo "ESTIMATE ABOVE \$$MAXUSD: ask the user, then re-run with --yes." >&2; exit 3
  fi
fi
# HARD cumulative cap (user: total testing cost <= $20; ops/spend_cap.json). --yes does NOT bypass it.
PLANNED_GUARD="$("$PY" -c "print(f'{$TOTAL * 1.15:.3f}')")"   # +15% margin on the estimate
"$PY" "$ROOT/ops/spend.py" check --planned "$PLANNED_GUARD" || exit 5
[[ $DRY -eq 1 ]] && { echo "dry run: nothing executed"; exit 0; }

TS="$(date -u +%Y%m%dT%H%M%SZ)"
OUT="$ROOT/logs/local/${LABEL}-${TS}"
mkdir -p "$OUT"
COMPOSE=(docker compose -f "$ROOT/oro/docker-compose.yml" -f "$ROOT/ops/compose.local.yml" --project-directory "$ROOT/oro" --env-file "$ROOT/oro/.env" --profile test)
[[ -n "$MODEL" ]] && export SANDBOX_MODEL="$MODEL"
cleanup() { "${COMPOSE[@]}" down >/dev/null 2>&1 || true; }
trap cleanup EXIT

echo "agent=$AGENT_ABS sha256=$(sha256sum "$AGENT_ABS" | cut -d' ' -f1)" | tee "$OUT/manifest.txt"
DONE_SEEDS=0
for S in "${SEED_ARR[@]}"; do
  echo "== seed $S =="
  LOG="$OUT/seed-$S.log"
  set +e
  "${COMPOSE[@]}" run --rm test --agent-file "$AGENT_ABS" --problems "$PROBLEMS" --seed "$S" 2>&1 | tee "$LOG"
  RC=${PIPESTATUS[0]}
  set -e
  RUNDIR="$(grep -oE 'Artifacts +[^ ]+' "$LOG" | tail -1 | awk '{print $2}' || true)"
  echo "$S rc=$RC rundir=$RUNDIR" >> "$OUT/manifest.txt"
  if [[ $RC -ne 0 ]]; then echo "seed $S failed (rc=$RC); stopping so a failed infra/config run is not averaged in" >&2; break; fi
  # re-check the cap after every seed against what is still planned
  LEFT=$(( ${#SEED_ARR[@]} - DONE_SEEDS - 1 )); DONE_SEEDS=$(( DONE_SEEDS + 1 ))
  if (( LEFT > 0 )); then
    NEED="$("$PY" -c "print(f'{$LEFT * $PROBLEMS * $EST * 1.15:.3f}')")"
    "$PY" "$ROOT/ops/spend.py" check --planned "$NEED" || { echo "stopping after seed $S: cap would be exceeded" >&2; break; }
  fi
done
"$PY" "$ROOT/ops/local_report.py" summarize "$OUT" --label "$LABEL"
