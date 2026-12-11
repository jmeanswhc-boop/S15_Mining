# Harness: how Claude Code, Codex and the user work on this repo together

User decisions (`docs/decisions.md`): H1 both tools on one repo; **R1 (2026-12-11): Claude Code builds both miners; Codex
runs operations, verification, tooling and analysis**; P1 only a public-safe subset is published. Shared by both tools:
one map (`AGENTS.md`), one guard, one board, one status file, plans in `docs/exec-plans/`, git with an `Agent:` trailer.

## Roles
| | Claude Code: **builder** | Codex: **operator, verifier, toolsmith, analyst** | User: **decider** |
|---|---|---|---|
| owns (writes) | `agents/icdi/`, `agents/tosky/`, `agents/tests/`; `docs/miners/<m>/{design,provenance}.md`; miner plans | `ops/`, `research/`, `harness/` tooling; `docs/research/`; `docs/miners/<m>/reviews/`; the morning facts in `STATUS.md` | decisions, budgets, wallets, OpenRouter, Codex trust |
| does | designs and codes each miner version; candidate test runs (the only role that spends the test budget, within the cap); gate evidence; stages files; runs `oro submit` after sign-off | morning refresh + race results; qualifier/pin checks; **independent gate verification** (sign-off); reviews of agent diffs; ban-risk audits; `ops/gate.py` and other tech debt; post-race analysis; docs gardening; `publish.py` | approves spend over the cap, overrides, re-registration, inference connect |
| never | writes `Verified-by: codex`; reviews its own work as evidence | writes miner code (guard R9); spends test budget without a board row from Claude or the user; writes `Verified-by: claude` | |
| sessions | one per miner (guard R6): "claude/icdi", "claude/tosky", plus shared sessions for docs | one per miner for reviews, "codex/shared" for ops/analysis/tooling | |

Why this split: building needs deep, continuous context on one miner at a time (Claude, per-miner sessions). Everything
around it is checkable and repetitive (Codex). Separating builder and verifier makes the submit gate a real two-person check,
and keeps Codex's reviews independent of Claude's reasoning.

## Daily timetable (UTC)
| time | Codex | Claude Code |
|---|---|---|
| ~03:30-06:00 (race done) | refresh (`ops/refresh.sh --stages meta,races,parse`), race results -> `STATUS.md`, board rows for anything that needs a decision; race analysis (B6-type rows) | reads STATUS; hold vs new version per `docs/strategy/strategy-v1.md` s6; plans the build |
| 06:00-11:00 | verification requests; reviews; tooling rows | builds; candidate runs (one Docker run at a time); writes gate evidence; adds "verify <hotkey> <sha12>" row |
| **by 12:00** | **sign-off deadline** for anything submitted today (`Verified-by: codex ... PASS` or `FAIL` + reasons) | applies review findings; re-runs if needed |
| 12:00-14:00 | | `oro submit` (guard R3 checks evidence + sign-off); records result; **14:00 cutoff** |
| 14:00-19:00 | qualifier + pin check for both hotkeys -> STATUS | nothing on racing agents; next-version design |
| 19:00 -> race end | quiet (no changes to racing agents) | design/plan work only |
If Codex is not running when a sign-off is needed, Claude asks the user; with the user's OK it logs `User-override: <sha12> ...`.

## Protocols
- **Verify request** (Claude -> Codex): evidence block in `docs/ops/submissions.md` + board row `verify <hotkey> <sha12>` (owner codex).
  Codex (skill `oro-verify-gate`) re-runs the free checks on the staged file, re-reads the run dirs, appends
  `Verified-by: codex <date time> UTC sha256 <sha12> a..e re-checked -> PASS` (or `-> FAIL: <reasons>`), sets the row to done.
- **Review** (Codex -> Claude): `docs/miners/<m>/reviews/<date>-<slug>.md` (verdict + findings ranked, file:line) + board row
  `apply review <file>` (owner claude). Claude answers each finding in the review file (fixed / won't fix + why).
- **Insight** (Codex analysis -> Claude): shared findings in `docs/research/`; findings about one of our miners only in
  `docs/miners/<m>/reviews/` (lane-bound). A board row points Claude at it.
- **Tooling change** (Codex): Claude reviews ops/harness changes that affect the gate or the runner before they are used as evidence.
- **Decision needed**: board row owner `user`, plus the question in `STATUS.md` "Waiting on the user". Neither tool decides it.

## Pieces
| piece | file | used by |
|---|---|---|
| instructions | `AGENTS.md` (Codex native; `CLAUDE.md` imports it) | both, every session |
| board | `harness/BOARD.md` (owners, status, due) | both, start and end of every session |
| live state | `harness/STATUS.md` | read first, update last |
| claims | `python3 harness/claim.py take|release|list|check` (local, atomic, expiring) | before editing a miner/shared script, before the submit gate |
| handoffs | `harness/handoffs/YYYY-MM-DDTHHMMZ-<tool>-<slug>.md` | unfinished work, cross-session continuation |
| plans | `docs/exec-plans/active/*.md` | every multi-step task |
| guard | `harness/guard.py` (PreToolUse hook in `.claude/settings.json` and `.codex/hooks.json`), self-test `harness/test_guard.py` | automatic: R1-R10 |
| tool permissions | `.claude/settings.json`, `.codex/rules/oro.rules` | automatic |
| skills | `.agents/skills/*/SKILL.md` (`.claude/skills` -> same files) | on demand |
| lint | `python3 harness/check.py` | end of every session, before every commit |
| public export | `python3 harness/publish.py [--push]` (allowlist + leak scan; branch `public` -> GitHub main) | Codex, when the user asks |

## Session protocol
1. **Start** (skill `oro-session`): `STATUS.md` -> `BOARD.md` (your rows) -> `claim.py list` -> newest handoff -> the plan.
   Pick ONE row (one lane); set it to `doing`; take the claim.
2. **Work** in small steps; log progress in the plan; evidence paths, not adjectives.
3. **End** (skill `oro-handoff`): row status, plan, `STATUS.md`, handoff if unfinished, claims released, `check.py` clean, commit.

## Concurrency rules (why they exist)
- **One miner per session** (guard R6): AGENTS.md rule 8 made mechanical; binds sessions, not tools.
- **One Docker run at a time**: `ops/local_test.sh` holds `logs/local/.runner.lock` (exit 6 = busy; never delete the lock).
- **One submitter per hotkey**: `claim.py take submit:<hotkey>`; guard R3 needs evidence + Codex sign-off (or a user override).
- **Append-only logs**: `docs/ops/submissions.md`, `docs/decisions.md`, plan logs, review files.
- **Git**: commit your own paths only; never rewrite history; never `git push` (guard R8; a pre-push hook refuses `main`).
- **Stop only what you started.**

## Codex notes
- Codex reads `.codex/hooks.json` and `.codex/rules/` only for a **trusted** project (board B11). Check: ask Codex to run
  `cat oro/.env`; the guard must block it.
- Codex's sandbox asks before Docker and network commands (`ops/refresh.sh`): approve per command or allow them in Codex.

## Claude Code notes
- Hooks load at session start: restart sessions opened before the hook was added (2026-12-11 ~07:20 UTC).
- Claude's auto-memory is private to Claude: anything Codex needs goes in `docs/`, `BOARD.md` or `STATUS.md`.
