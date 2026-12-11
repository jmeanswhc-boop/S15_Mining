---
name: oro-submit-gate
description: The mandatory ORO SN15 submit gate (AGENTS.md hard rule 3) - static check, local non-inferiority vs parent, spend projection, similarity (parent/sibling/public), cooldown - with the evidence block and exact command written to docs/ops/submissions.md BEFORE oro submit or oro pin. Use whenever a miner version might be submitted or pinned.
---

# Submit gate (both tools; one submitter per hotkey)

0. `python3 harness/claim.py take submit:<hotkey> --by <tool> --note "<agent-name>"`. HELD -> stop; someone else is submitting.
   Check user decisions for this submission in `docs/decisions.md` (D5/D6: first submissions are confirmed with the user unless a
   later decision says otherwise, e.g. T2 for tosky v2).
1. Stage the exact file: `cp agents/<m>/<file>.py agents/<m>/submit/<agent-name>.py`; `sha256sum` it. Everything below uses THIS file.
2. Gate items (copy the checklist block at the top of `docs/ops/submissions.md`):
   a. `.venv/bin/python ops/static_check.py agents/<m>/submit/<agent-name>.py` -> 0 errors; justify each WARN.
   b. >= 10 seeds, same seeds as the parent: `ops/local_report.py compare <parent-run> <cand-run>` -> both "non-inferior" lines PASS.
   c. worst-seed $/task x 1.8 x 90 <= $4.50 (printed by `local_report.py`).
   d. `.venv/bin/python ops/similarity.py ...` vs declared parent, vs the other hotkey's latest file (metric output only),
      vs public agents -> within AGENTS.md rule 3d limits.
   e. cooldown: last attempt from this hotkey >= 18 h ago (`docs/ops/submissions.md`, API); before 14:00 UTC for tonight's race.
3. Cross-review: the other tool reviews the evidence block and the diff vs the parent (skill `oro-cross-review`) when available;
   note "reviewed by <tool>" or "review not available" in the block.
4. Write the evidence block + exact command into `docs/ops/submissions.md` (full sha256). Any item red -> write it as RED, STOP, ask the user.
5. Run the exact command: `.venv/bin/oro submit --agent-name <NAME> --agent-file agents/<m>/submit/<NAME>.py --wallet-name icdi_oro --wallet-hotkey <icdi|tosky>`
   (the guard refuses it if the sha256[:12] is not in the log). A CLI timeout is not a failure: check the public queue before retrying
   (a retry burns an 18 h cooldown).
6. Record result, agent_version_id, next-allowed time in the log, the plan and `harness/STATUS.md`; release the claim; commit.
