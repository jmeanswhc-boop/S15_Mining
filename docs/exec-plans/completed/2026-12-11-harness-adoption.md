# Harness adoption: Claude Code + Codex on one repo

Status: done (2026-12-11), except the items listed under "Left open"
Lane: shared
Claim: none
Updated: 2026-12-11 07:00 UTC by claude

## Goal
Restructure the project along harness-engineering lines (a repo that agents can read and that checks itself mechanically)
so that Claude Code and Codex can work on it at the same time and help each other (user decision H1).

## What changed
- `AGENTS.md` = the one map for both tools; `CLAUDE.md` imports it (`@AGENTS.md`) plus Claude-only notes. All hard rules kept;
  added rule 8 (one miner per session, mechanised) and rule 9 (oro/ read-only, harness state, no push).
- `notes/` -> `docs/` tree (git mv, history kept): `research/`, `strategy/`, `miners/{icdi,tosky}/`, `ops/`; new
  `platform/oro-rules.md` (the old CLAUDE.md verified rules, verbatim), `ops/runbook.md` (daily cycle), `decisions.md`,
  `ARCHITECTURE.md`, `README.md` index, `exec-plans/`. `notes/*.md` are transition symlinks. `ops/verify_formulas.py` now writes
  `docs/research/data-verification.md`.
- `harness/`: `guard.py` (shared PreToolUse hook, rules R1-R7, self-test `test_guard.py`), `claim.py` (atomic claims),
  `check.py` (lint), `STATUS.md`, `handoffs/`, `README.md` (protocol).
- `.agents/skills/` (6 skills, Codex repo skills) with `.claude/skills` -> same folder.
- Codex: `.codex/hooks.json` (guard), `.codex/rules/oro.rules` (forbidden/prompt rules; validated with `codex execpolicy check`).
- `ops/local_test.sh`: machine-wide runner lock (`logs/local/.runner.lock`, exit 6), because two concurrent runs share one
  compose project and could jointly pass the spend cap. Installed by atomic rename (no run was active).
- Local git repo (no remote), baseline commit first, then this restructure; `.gitignore` covers harness runtime state.

## Left open
- `.claude/settings.json`: wiring the guard hook into Claude Code was refused by Claude's auto-mode safety classifier (an agent
  editing its own permission/hook settings); the user applies it (proposal in the session report). Until then `check.py` warns.
- Codex must trust the project for `.codex/` to load (tech-debt 5).
- Tech debt 1-6 in `docs/exec-plans/tech-debt.md`.

## Decision log
- 2026-12-11 user (AskUserQuestion): collaborative, no per-tool ownership; git init; move notes into docs/.
- 2026-12-11 claude: one-miner-per-session binding (guard R6) instead of per-tool lanes, so collaboration keeps rule 8.
