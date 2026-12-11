---
name: oro-verify-gate
description: Codex's independent verification of a staged ORO miner submission (two-person rule) - re-run the free gate checks on the exact staged file, re-read the run directories, check ban risks, and append a signed Verified-by line (PASS or FAIL) to docs/ops/submissions.md. Use when the board has a "verify <hotkey> <sha12>" row, or before any oro submit.
---

# Verify a submission (Codex; never the tool that built it)

Input: board row `verify <hotkey> <sha12>` and the evidence block in `docs/ops/submissions.md`. Deadline 12:00 UTC on submit day.
This session binds to that miner (guard R6). Spend nothing: every check below is free (no Docker runs).

1. `python3 harness/claim.py take submit:<hotkey> --by codex --note "verify <sha12>" --ttl 2h`; row -> `doing`.
2. Identity: `sha256sum agents/<m>/submit/<name>.py` equals the full sha256 in the block; the command in the block names this file and hotkey.
3. Re-run, do not trust the block:
   a. `.venv/bin/python ops/static_check.py agents/<m>/submit/<name>.py` -> 0 errors; each WARN justified in the block.
   b. `.venv/bin/python ops/local_report.py compare <base-run> <cand-run>` with the run dirs named in the block; check the
      candidate run's `manifest.txt` sha256 equals this file (a run of a different file is not evidence); >= 10 seeds, same seeds.
   c. worst-seed race projection <= $4.50 (printed by the compare); the per-task hard stop exists in the code path.
   d. `.venv/bin/python ops/similarity.py` vs the declared parent, vs the other hotkey's latest submitted file (numbers only),
      vs public agents: within AGENTS.md rule 3d.
   e. cooldown >= 18 h since this hotkey's last attempt (log + API); now is before 14:00 UTC for tonight's race.
4. Ban-risk read (AGENTS.md rule 4) of the diff vs the previous version of this miner (`git diff <prev> -- agents/<m>/`):
   ids, lookup tables, suite text, wall-clock/env/validator routing, obfuscation.
5. Append ONE line under the block (only Codex writes this; guard R10):
   `Verified-by: codex <YYYY-MM-DD HH:MM> UTC sha256 <sha12> a..e re-checked -> PASS`
   or `... -> FAIL: <item>: <reason>` (FAIL also gets a review file in `docs/miners/<m>/reviews/` and a board row for claude).
   A user override of a failed item is the user's: note it as FAIL and let Claude log the `User-override:` line if the user says so.
6. Row -> `done` (or `blocked` with the reason); release the claim; commit (`Agent: codex`).
