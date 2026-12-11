---
name: oro-session
description: Start-of-session routine for the ORO SN15 repo (Claude Code or Codex) - read live status, claims, handoffs and the active plan, pick ONE miner lane, take a claim. Use at the start of any working session in this repo, or when asked "what's the state / what should I do next".
---

# Start a session (either tool)

1. Read `harness/STATUS.md` (live state: what races, cooldowns, spend, what runs, what waits on the user).
2. `harness/BOARD.md`: your rows (owner = your tool). Roles: Claude Code builds the miners; Codex does operations,
   verification, reviews, tooling, analysis (`harness/README.md` "Roles" and "Daily timetable"). Pick ONE row; set it to `doing`.
   Then `python3 harness/claim.py list` (who works on what right now) and `ls -t harness/handoffs/ | head -3`.
3. Open the active plan you will continue: `ls docs/exec-plans/active/`. No plan for multi-step work? Create one from
   `docs/exec-plans/README.md` before starting.
4. Choose ONE lane for this session: `icdi`, `tosky` or `shared` (ops/research/docs/harness). The guard binds the session to
   the first miner whose unreleased files it touches (AGENTS.md rule 8); you cannot switch miners later in this session.
5. Take the claim you need, e.g. `python3 harness/claim.py take miner:tosky --by codex --note "tosky v2: cost cut" --ttl 4h`.
   HELD by someone else -> do not edit that area: review it (skill `oro-cross-review`), or take other work from STATUS "Next actions".
6. Time check (UTC): submit window closes 14:00; race starts 19:00 (do nothing to the agents 19:00 -> results); refresh after ~03:00.
7. Before spending money (Docker runs): `.venv/bin/python ops/spend.py status`; anything over $2 or over the cap -> ask the user.

End the session with skill `oro-handoff`.
