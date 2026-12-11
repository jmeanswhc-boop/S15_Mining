# Ops runbook: daily cycle, local testing, submitting

Status: **current**. Daily cycle moved verbatim from the old `CLAUDE.md` (2026-12-11). Procedures as skills: `.agents/skills/`
(`oro-daily-cycle`, `oro-local-test`, `oro-submit-gate`). Platform facts: `docs/platform/oro-rules.md`.

## Daily cycle (UTC)
- ~03:00-06:00 `ops/refresh.sh --stages meta,races,parse` (race N done): record top, threshold, our versions' pooled/window
  in `harness/STATUS.md` (and in the plan that owns the decision).
- Decide hold vs resubmit with `docs/strategy/strategy-v1.md` section 6 rules (a version needs 3 races for a full window; do not churn).
- Submit window closes 5 h before 19:00 UTC = **14:00 UTC** (submit earlier: the evaluation queue needs hours).
- 14:00-19:00 pin check (`oro pin` locked once QUALIFYING_CLOSED), confirm both hotkeys are qualifiers (`races/current`).
- 19:00 race starts; do nothing to the agents. Next morning: pull results, update docs, plan.

Who does it: whichever tool is started first in the morning takes `claim.py take data --by <tool>` and runs the refresh;
the other reads the result from `harness/STATUS.md`. `ops/refresh.sh` is also flock-protected (`data/.collect.lock`).

## Local testing (Docker runner)
- Prereqs (user, once): images built, `OPENROUTER_API_KEY` in `oro/.env` (see `docs/ops/setup-env.md`; agents never read `.env`).
- `ops/local_test.sh --agent agents/<m>/agent.py --label <m>-<tag>`: >= 10 seeds (default 101..110) for gate evidence;
  `--smoke` (1 seed) is plumbing only. Always `--dry-run` first to see the estimate and the cap check.
- One run at a time machine-wide: the script holds `logs/local/.runner.lock` (exit 6 = another run is active; its holder is in
  `logs/local/.runner.holder`). Do not work around it: two runs share one compose project.
- Spend: `ops/spend.py status`; the cumulative cap in `ops/spend_cap.json` is the user's (hard rule 6).
- Compare candidate vs parent on the SAME seeds: `ops/local_report.py compare logs/local/<base> logs/local/<cand>`.

## Submitting
- Only via the gate (AGENTS.md hard rule 3; skill `oro-submit-gate`): evidence block + exact command in
  `docs/ops/submissions.md` first, then `oro submit`. The guard checks that the file's sha256[:12] is in that log.
- Stage the exact file under `agents/<m>/submit/<agent-name>.py` and log its full sha256.
- After submitting: record the agent_version_id and next-allowed time in `docs/ops/submissions.md` and `harness/STATUS.md`.

## If a hotkey is pruned
The user re-registers (never an agent): see `docs/ops/setup-env.md` for the exact command.
