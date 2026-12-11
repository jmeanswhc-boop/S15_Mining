---
name: oro-handoff
description: End-of-session routine for the ORO SN15 repo - update the plan and harness/STATUS.md, write a handoff for the next session or the other tool, release claims, run harness/check.py, commit with an Agent trailer. Use when finishing or pausing work, when blocked by the guard's one-miner rule, or when asking the other tool to continue or review.
---

# End a session / hand work over

1. Plan: append to the Progress log (and Decision log) of the active plan in `docs/exec-plans/active/`; tick finished steps.
   Done? `git mv` it to `docs/exec-plans/completed/` and write the outcome at the top.
2. `harness/BOARD.md`: set your row's status (`done` + evidence path, `review`, or `blocked` + why); add rows for follow-ups
   and requests to the other tool (verify / apply review / decision for the user).
3. `harness/STATUS.md`: update only the facts that changed (versions, cooldowns, spend from `ops/spend.py status`, runs,
   waiting-on-user, next actions) and the `Updated:` line. Keep it short; history belongs in plans and logs.
4. User decisions made this session -> append a row to `docs/decisions.md` (also mention it in the plan).
5. Unfinished, or another session must continue (e.g. the other miner)? Write
   `harness/handoffs/<YYYY-MM-DDTHHMMZ>-<claude|codex>-<slug>.md` from the template in `harness/handoffs/README.md`.
   Summaries, paths, sha256s and numbers only: never a miner's code or prompt text.
6. Release your claims: `python3 harness/claim.py release <scope> --by <claude|codex>` (keep one only if a run you started
   is still going; say so in the handoff).
7. `python3 harness/check.py` must print no ERROR (fix or explain WARNs).
8. Commit your own paths only:
   `git add <paths> && git commit -m "<what and why>" -m "Agent: <claude|codex>"`
   (Claude also adds its Co-Authored-By line). Never `git push` (guard R8; the public subset goes out only via `harness/publish.py`), never rewrite history.
