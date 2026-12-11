# Tech debt and harness gaps (append-only list; close items with a date)

Priority: P1 = can cost a race, money or a ban; P2 = slows or confuses agents; P3 = tidy-up.

| # | pri | item | added | state |
|---|---|---|---|---|
| 1 | P2 | `notes/*.md` are transition symlinks to `docs/` for sessions started before 2026-12-11 07:00 UTC. Remove `notes/` after 2026-12-14 (`git rm -r notes`), then drop the `notes/` patterns from `harness/guard.py` LANE_PATTERNS. `harness/check.py` warns if a symlink became a real file. | 2026-12-11 | open |
| 2 | P1 | Submit gate is checked by hand (skill `oro-submit-gate`). Write `ops/gate.py <agent> --parent ... --base-run ... --cand-run ...` that runs a-d mechanically and prints the evidence block for `docs/ops/submissions.md`; the guard could then require a gate PASS line rather than only the sha256. | 2026-12-11 | open |
| 3 | P2 | Guard R6 (one miner per session) sees explicit paths only. Recursive shell searches (`grep -r`, `rg` over `.`), `git diff`/`git show`/`git log -p` without a pathspec can still print both miners' code. Convention for now: give a pathspec (`git diff -- agents/tosky`). | 2026-12-11 | open |
| 4 | P3 | `agents/<m>/` holds duplicate gate and parent copies next to `agent.py`, and `logs/` holds candidate copies (`logs/*-candidate.py`). Move evidence copies to `agents/<m>/archive/` with sha256 in the name so lane patterns and git cover them. | 2026-12-11 | open |
| 5 | P2 | Codex loads project `.codex/` config (hooks, rules) only for a trusted project; `/home/icdi/Documents/ORO` is not yet in `~/.codex/config.toml` `[projects]` (the user trusts it on Codex's first-run prompt). Until then the guard is not active in Codex sessions. | 2026-12-11 | open (user) |
| 6 | P3 | `harness/STATUS.md` is updated by hand; a `harness/status.py` could fill the machine part (spend, claims, runner lock, cooldown times, latest race) from logs/duckdb. | 2026-12-11 | open |
