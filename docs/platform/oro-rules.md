# ORO platform rules we verified (2026-12-09)

Status: **current**. Moved verbatim from the old `CLAUDE.md` "Verified rules" section on 2026-12-11 (harness restructure).
Row-by-row checks: `docs/research/data-verification.md` (`ops/verify_formulas.py`). Higher sources win (AGENTS.md "Sources of truth");
when one of these changes, update this file with the date and the evidence.

## Race and scoring
- Race cycle: qualifying closes **19:00 UTC daily**; race runs ~6-10 h (done ~01:20-05:20 UTC next day).
- anchor = mean of the top ceil(n/2) raw race scores; delta = raw - anchor.
  **pooled = anchor(latest race) + mean(last 3 deltas)**, missed races = delta 0 (10,807/10,807 rows within 1e-4).
  Within one race the anchor cancels, so only *mean deltas* are compared between agents.
- Challenger needs pooled >= top pooled + margin; margin = 0.011 * 0.5^(days_as_top/3.5) (API `/top` policy).
  Necessary condition held in every replayed top change; the public rank-1 took the top 20/20 times.
- Elimination: after each race the bottom 65% by RAW race score are out (incumbent + winner exempt);
  applies to the agent *version*; a new version re-qualifies. Qualifying set is public (scores ~0.8-0.95) and
  does not predict race scores; qualifying threshold 0.55.

## Submissions
- Cooldown **18 h per hotkey** from every attempt that passes auth: accepted or integrity-rejected = full 18 h;
  security-rejected = reduced; hardcoded task/product ids = **hotkey banned**. 1 request/min/hotkey.
- Code release: a top agent's code immediately; any other version 5 days after submission. Never submit
  work derived from another hotkey's *unreleased* code or prompts (checked separately).

## Inference cost
- Inference is billed to our OpenRouter account via a per-run scoped key: cap **$2 qualifying / $5 race**, 1 h expiry.
  Tasks run as separate processes (one uid, private dir): an agent cannot share a spend counter across tasks,
  so it self-caps **per task** (target <= $0.045/task, hard stop $0.05; 90 tasks x $0.05 = $4.50).
- Race run (race 48): 90 tasks = 2 worlds x 45, >=2 validator runs per agent; raw score = mean of included runs.
  Race 48 was the first 2-world race (earlier races: 1 world x 90): anchor 0.146 (race 47: 0.391), top-30 pass rate 0.15 (0.41);
  tool names are renamed per task. Races run $4-5 per validator run, the $5 key cap binds (77% of race-48 runs >= $4.90).

## Agent contract
- One file, sync `agent_main(problem_data)`, 1 tool call per step via `/environment/call`, 1 MB, UTF-8,
  imports limited (`ops/static_check.py` mirrors docs/miners/code-requirements). Race worlds differ in tools: never assume them.

## Moved out (private, not published)
- Research targets (where the points are, target delta): `docs/research/targets.md`.
- Our chain facts (UIDs, prune risk, balance): `docs/ops/chain-facts.md`.
