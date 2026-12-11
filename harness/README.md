# Harness: how Claude Code and Codex work on this repo together

User decision H1 (2026-12-11, `docs/decisions.md`): both tools help on everything; there is no per-tool ownership.
What keeps that safe is the same for both tools: one instruction map (`AGENTS.md`), one guard, one claims board,
one status file, plans in `docs/exec-plans/`, and git history with an `Agent:` trailer.

## Pieces
| piece | file | used by |
|---|---|---|
| instructions | `AGENTS.md` (Codex: native; Claude: `CLAUDE.md` imports it) | both, every session |
| live state | `harness/STATUS.md`: versions racing, cooldowns, spend, what runs now, next actions | read first, update last |
| claims | `python3 harness/claim.py take|release|list|check` -> `harness/claims/` (local, atomic, with expiry) | before editing a miner/shared script, before the submit gate |
| handoffs | `harness/handoffs/YYYY-MM-DDTHHMMZ-<tool>-<slug>.md` | when work continues in another session or tool |
| plans | `docs/exec-plans/active/*.md` | every multi-step task |
| guard | `harness/guard.py` (PreToolUse hook in `.claude/settings.json` and `.codex/hooks.json`), self-test `harness/test_guard.py` | automatic |
| tool permission layers | `.claude/settings.json` (deny/ask/allow), `.codex/rules/oro.rules` (forbidden/prompt) | automatic |
| skills | `.agents/skills/*/SKILL.md` (`.claude/skills` -> same files) | on demand |
| lint | `python3 harness/check.py` | end of every session, before every commit |

## Session protocol
1. **Start** (skill `oro-session`): `harness/STATUS.md` -> `claim.py list` -> newest handoff -> the active plan you continue.
   Decide which ONE miner (if any) this session works on; take its claim.
2. **Work**. Small steps; log progress in the plan; evidence paths, not adjectives.
3. **Review**: work that becomes gate evidence or a submitted file is reviewed by the *other* tool (skill `oro-cross-review`).
4. **End** (skill `oro-handoff`): plan + `STATUS.md` updated, handoff written if unfinished, claims released,
   `harness/check.py` clean, commit (`git add <paths>`; message ends with `Agent: claude|codex`).

## Concurrency rules (why they exist)
- **One miner per session** (guard R6): a session that has read icdi's unreleased code must not write tosky's (and vice versa);
  this is AGENTS.md rule 8 made mechanical. It binds sessions, not tools: Codex and Claude may each work on either miner.
  If you are blocked by R6, finish, write a handoff, and let a fresh session (either tool) continue.
- **One Docker run at a time**: `ops/local_test.sh` holds `logs/local/.runner.lock` (two runs would share one compose project and
  could jointly pass the spend cap). Exit 6 = busy: do something else, never delete the lock.
- **One submitter per hotkey**: `claim.py take submit:<hotkey>` before the gate; the guard also refuses `oro submit` without the
  file's sha256 in `docs/ops/submissions.md`.
- **Append-only logs**: `docs/ops/submissions.md`, `docs/decisions.md`, plan logs. Add entries; never rewrite another's.
- **Git**: commit only your own paths (`git add <paths>`, not `git add -A` while another session is mid-change); never rewrite
  history; no remote exists, so never push. Look at `git status` before committing.
- **Stop only what you started** (your own processes, your own claims).

## Who does what (default; either tool may do any of it)
Neither tool owns a miner. Useful default because of different strengths and to get two independent views:
the tool that builds a change does not review it; the morning data refresh is done by whichever tool starts first (claim `data`).

## Codex notes
- Codex reads `.codex/hooks.json` and `.codex/rules/` only for a **trusted** project: accept "trust this folder" when Codex first
  opens `/home/icdi/Documents/ORO` (tech-debt item 5). Check: start Codex here and run `cat oro/.env`; the guard must block it.
- Codex's sandbox may need approval for Docker (`ops/local_test.sh`) and network (`ops/refresh.sh`): approve per command.

## Claude Code notes
- Hooks load at session start: sessions opened before 2026-12-11 07:00 UTC run without the guard; restart them.
- Claude's auto-memory is private to Claude: put anything Codex also needs in `docs/` (decisions) or `harness/STATUS.md`.
