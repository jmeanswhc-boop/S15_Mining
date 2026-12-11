@AGENTS.md

# Claude Code specifics (everything shared lives in AGENTS.md, so Codex sees it too)

- **Your role: builder of both miners** (decision R1). Work one miner per session; request Codex's verification and reviews
  through `harness/BOARD.md`; apply review findings; submit only after Codex's PASS line or a logged user override.

- Skills: `.claude/skills` is a symlink to `.agents/skills` (same skills as Codex): `oro-session`, `oro-handoff`,
  `oro-daily-cycle`, `oro-local-test`, `oro-submit-gate`, `oro-cross-review`.
- Guard: `harness/guard.py --tool claude` as a PreToolUse hook in `.claude/settings.json` (hooks load at session start).
  A "BLOCKED by harness/guard.py" message is a rule, not an error: follow its instruction, do not route around it.
- Auto-memory is private to Claude: anything Codex also needs goes in `docs/decisions.md`, a plan, or `harness/STATUS.md`.
- Commits: end the message with `Agent: claude` and the Co-Authored-By line.
- The platform rules that used to be in this file are in `docs/platform/oro-rules.md`; the daily cycle is in `docs/ops/runbook.md`.
