---
name: oro-local-test
description: Run an ORO miner agent in the Docker local runner (practice world) on fixed seeds, within the user's cumulative spend cap, and compare it with its parent. Use for any local test, smoke test, gate run, baseline run or cost measurement of an agent file.
---

# Local test (Docker runner). Reference: docs/ops/runbook.md "Local testing"

Rules: costs real money (OpenRouter); cumulative cap in `ops/spend_cap.json` is the user's; one run at a time machine-wide;
downloaded agents run only here, never on the host.

1. Budget: `.venv/bin/python ops/spend.py status`. Estimated run > $2 or > remaining cap -> stop and ask the user
   (state seeds x problems x $/task). `--yes` never bypasses the cap.
2. Plan the run: same seeds as the parent's baseline run (default `101..110`), same `--problems`. Find the parent run
   in `logs/local/` (`<parent>-base-*`; the miner's plan names it). Smoke first if the code changed a lot: `--smoke --seeds 101 --problems 1`.
3. Dry run: `ops/local_test.sh --agent agents/<m>/<file>.py --label <m>-<tag> --problems K --dry-run`.
4. Run (in the background if your tool allows; it takes minutes): same command without `--dry-run`.
   Exit 6 = another test holds `logs/local/.runner.lock` (see `logs/local/.runner.holder`): wait, never delete the lock.
   Exit 3 = estimate over `--max-usd` (ask the user, then `--yes`). Exit 5 = cap would be exceeded (ask the user).
5. Compare: `.venv/bin/python ops/local_report.py compare logs/local/<base-run> logs/local/<cand-run>` -> the "non-inferior"
   lines for gate b, and the x1.8 race projection for gate c.
6. Log the result (run dir, mean, worst, $/task, projection) in the miner's plan; if it is gate evidence, in
   `docs/ops/submissions.md` too. Never average in a failed seed (the script stops on infra failure).
