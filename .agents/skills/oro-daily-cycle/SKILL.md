---
name: oro-daily-cycle
description: Daily ORO SN15 race-cycle routine (UTC) - morning data refresh after the race, record top/threshold/our pooled scores, hold-vs-resubmit decision, 14:00 submit cutoff, 14:00-19:00 pin and qualifier check. Use for "morning check", "race results", "did we qualify", "pin check", or any status question about races.
---

# Daily cycle (UTC). Reference: docs/ops/runbook.md, docs/platform/oro-rules.md

## Morning (~03:00-06:00, after race N finished)
1. `python3 harness/claim.py take data --by <tool> --note "morning refresh" --ttl 1h` (HELD -> someone else is on it; read STATUS later).
2. `ops/refresh.sh --stages meta,races,parse` (~2 min; network; resumable; <= 1 req/s is built in).
3. From `data/sn15.duckdb` (or the API: `ops/oroapi.py`): current top + pooled + days as top (margin = 0.011 * 0.5^(days/3.5)),
   our versions' raw score, delta vs anchor, pooled, races in window, eliminated or not.
4. Write the numbers into `harness/STATUS.md` and the miner's active plan (progress log). Release the `data` claim.
5. Hold vs resubmit: `docs/strategy/strategy-v1.md` section 6. A version needs 3 races for a full window: do not churn.
   A resubmit decision that is not already covered by `docs/decisions.md` goes to the user.

## Before 14:00
- Any submission must be through skill `oro-submit-gate` and accepted before 14:00 (the evaluation queue needs hours).

## 14:00-19:00
- Confirm both hotkeys are qualifiers (`races/current` via the API); pin check (`oro pin` is locked once QUALIFYING_CLOSED).
  Record in STATUS.

## 19:00 -> results
- Race runs ~6-10 h. Change nothing on the racing agents.
