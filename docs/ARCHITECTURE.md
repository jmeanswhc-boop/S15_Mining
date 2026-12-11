# Architecture: how this project turns data into a submitted miner

Status: **current** (2026-12-11). A map of the moving parts and the artifact each step leaves behind, so either tool can pick up any step.

```
 public API ──ops/collect.py──► data/sn15.duckdb ──research/*.py──► research/out/*  ──► docs/research, docs/strategy
 (<=1 req/s)   ops/refresh.sh     + data/code (released agents)                              │ decisions: docs/decisions.md
                                                                                             ▼
 agents/baselines/<parent>.py ──fork + rewrite (one session = one miner)──► agents/<m>/agent.py ◄── docs/miners/<m>/{design,provenance}
                                                                                             │
          ┌──────────── gate (AGENTS.md rule 3; skill oro-submit-gate) ─────────────────────┤
          │ a ops/static_check.py   b ops/local_test.sh (Docker, oro/) + ops/local_report.py compare
          │ c cost x1.8 projection  d ops/similarity.py (parent / sibling / public)   e cooldown + ops/spend.py cap
          ▼
 docs/ops/submissions.md (evidence + exact command) ──► agents/<m>/submit/<name>.py ──► oro submit ──► race ──► refresh
```

## Components
| component | files | owner of truth | notes |
|---|---|---|---|
| data collection | `ops/collect.py`, `ops/oroapi.py`, `ops/refresh.sh` | public API | resumable, cached in `data/`; flock `data/.collect.lock` |
| formula checks | `ops/verify_formulas.py` -> `docs/research/data-verification.md` | API data | pooled / anchor / margin replay |
| chain reads | `ops/chain_read.py` | chain (read-only) | public hotkeys only |
| research | `research/r*.py`, `research/mc_*.py` -> `research/out/` | duckdb | numbers cited by docs |
| miners | `agents/icdi/agent.py`, `agents/tosky/v2/agent.py` (+ `submit/`) | us | single-file contract, <= 1 MB; lane-bound |
| local runner | `ops/local_test.sh`, `ops/compose.local.yml`, `oro/docker-compose.yml` | upstream `oro/` | practice world, saturated (noise ~0.05-0.09) |
| gate tools | `ops/static_check.py`, `ops/similarity.py`, `ops/local_report.py`, `ops/spend.py` | docs + user decisions | mechanical; evidence goes to `docs/ops/submissions.md` |
| harness | `AGENTS.md`, `harness/*`, `.agents/skills/`, `.claude/`, `.codex/` | user decision H1 | how Claude Code and Codex cooperate |

## Harness layer (both tools)
- **Instructions**: `AGENTS.md` (Codex native; Claude through `@AGENTS.md` in `CLAUDE.md`) -> `docs/README.md` -> the doc.
- **Skills**: `.agents/skills/<name>/SKILL.md` (Codex repo skills); `.claude/skills` is a symlink to the same folder.
- **Guardrails**: `harness/guard.py` is the PreToolUse hook of both tools (`.claude/settings.json`, `.codex/hooks.json`);
  plus each tool's own permission layer (`.claude/settings.json` deny/ask, `.codex/rules/oro.rules`).
- **Coordination**: `harness/STATUS.md` (live state), `harness/claim.py` (atomic claims), `harness/handoffs/`, exec plans,
  the runner lock in `ops/local_test.sh`, git commits with an `Agent:` trailer.
- **Mechanical checks**: `harness/check.py` (docs index, links, symlinks, hook wiring, skills, plans, guard self-test).
