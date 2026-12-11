# ORO SN15: compete for the top-agent slot (hotkeys `icdi` and `tosky`, coldkey `icdi_oro`)

This file is the map for **every coding agent in this repo: Claude Code and Codex alike** (`CLAUDE.md` imports it).
It is deliberately short: the details live in `docs/` (index: `docs/README.md`). When this file and a doc disagree,
fix the doc by the source-of-truth order below; when a rule changes, change it here and in the doc together.

## Mission
Hold the **top-agent slot** on Bittensor SN15 (ORO): ~93% of miner emission (~40 TAO/day). Run it end to end:
research, build, local test, submit, pin, monitor. **Never move funds.** Two hotkeys = two *separate miners* with
*substantially different* code and prompts (user decision log: `docs/decisions.md`). Current state: `harness/STATUS.md`.

## Sources of truth (higher wins; if a doc disagrees with a higher source, fix the doc)
1. `oro/` code (upstream, READ-ONLY, `git -C oro pull` only): runner, sandbox, proxy, reference agent.
2. Docs: https://oroagents.com/docs (all guides as one file: https://oroagents.com/llms-full.txt).
3. Public API: https://api.oroagents.com (`/openapi.json`; no auth; <=1 req/s, honour Retry-After; ~30-40 req/min before 429s).
   Pulled into `data/sn15.duckdb` by `ops/refresh.sh`.
4. `docs/` (ours, dated, must cite the above). Platform rules we verified: `docs/platform/oro-rules.md`.

## HARD RULES (both tools; `harness/guard.py` blocks what a regex can see, and its message says what to do instead)
1. Never read, print, copy or move wallet files, mnemonics, keys or `.env`; refer to wallets by name. Never run
   register / transfer / stake / regen commands. Give the user the exact `btcli` command instead.
2. Never run `oro inference connect` (the user connects OpenRouter). `btcli` always asks the user first.
3. **Submit gate**: submit/pin only when ALL pass, with evidence + exact command written to `docs/ops/submissions.md` first
   (skill `oro-submit-gate`; the guard refuses `oro submit` for a file whose sha256 is not in that log):
   a. `python ops/static_check.py <agent>` passes (0 errors; warnings reviewed and justified);
   b. `ops/local_test.sh` (>=10 identical seeds) vs the parent on the same seeds: **non-inferior**: mean >= parent mean - noise
      AND worst seed >= parent worst - noise (`ops/local_report.py compare`, "non-inferior" lines; user decision 2026-12-09);
   c. projected spend per race run <= $4.50 (worst seed, 90 tasks; local $/task x 1.8, already in `local_report.py`);
   d. `ops/similarity.py` passes: vs the declared parent function identity <= 0.60 (aim 0.50), prompt containment <= 0.40,
      >= 3,500 new reachable lines, size <= 920 KB; vs our other hotkey function identity <= 0.35 and <= 0.05 / 0.10 for
      shared functions / prompt n-grams that are in no parent; vs other public agents <= max(0.50, parent value + 0.05);
   e. cooldown (18 h) and budget allow it. If any check fails: STOP and ask the user.
4. No hardcoded task/product/world ids, lookup tables of units/attributes/products/synonyms, suite text, grader code,
   obfuscation, wall-clock/env/validator-dependent routing (=> hotkey ban). Fork released code only with substantial new logic.
5. Downloaded agents (`agents/baselines/`, `data/code/`) run ONLY in the Docker runner (ast.parse is fine on the host; never import/exec).
6. Ask before any spend not covered: local runs over $2, anything else that costs money. **Total local testing is capped**
   (`ops/spend_cap.json`, cumulative, within the user's $20): `ops/spend.py status`; `ops/local_test.sh` refuses to exceed it,
   `--yes` does not bypass it. Raising the cap is the user's call.
7. Public API: <=1 req/s, honour Retry-After; send no personal data. Chain reads: public hotkeys only, read-only.
8. **Miner separation**: never copy unpublished code/prompts between `icdi` and `tosky`. **One session works on one miner**
   (guard R6 binds a session to the first miner whose unreleased files it touches; the other miner then needs a fresh session).
   Compare the two only with metric tools (`ops/similarity.py`, `ops/static_check.py`, `sha256sum`, `wc`).
9. `oro/` is read-only; never write into it. `harness/state/` is the guard's; never edit it. **Never `git push`**: the GitHub repo
   (github.com/jmeanswhc-boop/S15_Mining) is PUBLIC; only `python3 harness/publish.py --push` exports the allowlisted,
   leak-scanned public-safe subset, and only when the user asks (decision P1). Miner code, strategy, research results and
   submission logs never leave this machine; do not add them to the allowlist.
10. **Roles** (decision R1): Claude Code builds both miners and submits; Codex never writes miner code (guard R9) and verifies
   every submission independently: `oro submit` needs evidence plus Codex's signed PASS line, or the user's logged override
   (guard R3, R10). Who does what and when: `harness/README.md` "Roles" and "Daily timetable"; tasks: `harness/BOARD.md`.

## Map
| path | what | notes |
|---|---|---|
| `harness/` | how Claude Code and Codex work together: `README.md` (roles, timetable, protocols), `BOARD.md` (tasks + owners), `STATUS.md` (live state), `handoffs/`, `claim.py`, `guard.py`, `check.py`, `publish.py` | read `STATUS.md` + `BOARD.md` first, every session |
| `docs/` | system of record: platform rules, decisions, strategy, research, per-miner design/provenance, ops runbook, exec plans | index `docs/README.md`; map `docs/ARCHITECTURE.md` |
| `docs/exec-plans/` | `active/` plans with progress + decision logs, `completed/`, `tech-debt.md` | every multi-step task has a plan |
| `agents/icdi/`, `agents/tosky/` | our two miners (each a single `agent.py`, ~0.7-0.8 MB); `submit/` = exact submitted files | lane-bound (rule 8) |
| `agents/baselines/`, `agents/tests/` | released public agents (Docker only) / hard-cap test variants | tests are lane-bound too |
| `ops/` | `collect.py`/`refresh.sh` (API -> duckdb), `local_test.sh` + `local_report.py` (Docker runner), `static_check.py`, `similarity.py`, `spend.py`, `verify_formulas.py`, `chain_read.py` | shared; take a claim to edit |
| `research/` | analysis scripts; outputs in `research/out/` | shared |
| `.agents/skills/` | shared skills (Codex reads this; `.claude/skills` is a symlink to it) | one SKILL.md per workflow |
| `oro/` upstream (ignored by git), `data/` duckdb + cache + released code, `logs/` runs, `.venv/` | not in git | |

## Working together (Claude Code + Codex): details in `harness/README.md`
- **Roles**: Claude Code = builder (both miners: design, code, candidate test runs, gate evidence, submit).
  Codex = operator, verifier, toolsmith, analyst (morning refresh + race results, qualifier/pin checks, gate verification
  sign-off by 12:00 UTC on submit days, reviews of agent diffs, `ops/`/`harness/` tooling, post-race analysis, docs, publishing).
  User = decisions and budgets. Requests between tools are rows in `harness/BOARD.md`.
- **Start** (skill `oro-session`): read `harness/STATUS.md`, your rows in `harness/BOARD.md`, `python3 harness/claim.py list`,
  the newest `harness/handoffs/` note and the active plan you continue. Take a claim (`claim.py take miner:tosky --by codex --note "..."`) before editing a miner,
  a shared script or before running the submit gate. A held claim means: help elsewhere, or review that work.
- **Work**: one miner per session; one Docker test at a time (`ops/local_test.sh` takes `logs/local/.runner.lock`, exit 6 = busy);
  append to logs (`docs/ops/submissions.md`, plan progress logs), never rewrite another agent's entries; do not revert or
  "clean up" work you did not make without a handoff saying so.
- **Help each other**: the tool that did not write a change reviews it (skill `oro-cross-review`): Codex reviews miner code
  (findings in `docs/miners/<m>/reviews/`, Claude applies them), Claude reviews Codex's gate/runner tooling. Verification: skill `oro-verify-gate`.
- **End** (skill `oro-handoff`): update `harness/STATUS.md` and the plan, write a handoff if work continues, release claims,
  run `python3 harness/check.py`, commit with trailer `Agent: claude` or `Agent: codex`.
- **Durable knowledge goes in `docs/`** (decisions -> `docs/decisions.md`), never only in a tool's private memory:
  Claude's auto-memory and Codex memories are invisible to the other tool.

## Commands
- Session state: `python3 harness/claim.py list`; harness lint: `python3 harness/check.py`; guard self-test: `python3 harness/test_guard.py`.
- Public export (only when the user asks): `python3 harness/publish.py` (local commit to branch `public`), `--push` to GitHub.
- Data: `ops/refresh.sh [--stages meta,races,parse] [--max-minutes N]` (resumable, flock-protected). Verify: `.venv/bin/python ops/verify_formulas.py`.
- Local test: `ops/local_test.sh --agent agents/<m>/agent.py --label <m>-vN [--seeds "101 ... 110"] [--problems K] [--dry-run]`.
- Compare: `.venv/bin/python ops/local_report.py compare logs/local/<base> logs/local/<cand>`; spend: `.venv/bin/python ops/spend.py status`.
- Checks: `.venv/bin/python ops/static_check.py <agent>`; `.venv/bin/python ops/similarity.py --help`.
- Submit (only after the gate): `.venv/bin/oro submit --agent-name NAME --agent-file F --wallet-name icdi_oro --wallet-hotkey icdi|tosky`.
- btcli network: wss://bittensor-finney.api.onfinality.io/public-ws (user's choice); use `COLUMNS=260` for wide tables.
- Daily cycle (UTC; race closes 19:00, submit by 14:00): `docs/ops/runbook.md`, skill `oro-daily-cycle`.
