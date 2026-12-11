# S15_Mining: harness for an ORO (Bittensor SN15) mining workspace

Public subset of a private working repo: the **agent harness** that lets Claude Code and Codex work on one project
together (instructions map, shared skills, a PreToolUse guard for both tools, claims, lint), plus the ops tooling
(public-API collector, Docker local-test wrapper, static/similarity checks, spend cap).

Not included (private): miner agent code, strategy, research results, submission logs, live status.
Paths in the docs that point at those files are intentionally absent here.

Start with `AGENTS.md` (the map), then `harness/README.md` (how the two tools cooperate) and `docs/ARCHITECTURE.md`.
