# docs/: index (system of record)

Every file under `docs/` is listed here (`harness/check.py` fails otherwise). **Lane**: `shared` = anyone; `icdi` / `tosky` =
contains that miner's unreleased design (one session = one miner, AGENTS.md rule 8). **Status**: current / partly superseded / log / history.

| doc | what | lane | status |
|---|---|---|---|
| `ARCHITECTURE.md` | pipeline map: data -> research -> miner -> gate -> submit, plus the harness layer | shared | current |
| `platform/oro-rules.md` | verified ORO rules: race cycle, pooled score, margin, elimination, cooldown, cost caps, contract | shared, public | current |
| `ops/runbook.md` | daily cycle (UTC), local testing, submitting | shared | current |
| `exec-plans/README.md` | how plans work + template | shared | current |
| `exec-plans/tech-debt.md` | known gaps in tooling/harness, with priority | shared | log |
| `exec-plans/completed/2026-12-11-harness-adoption.md` | this restructure: what changed and why | shared | done |

Review files: `miners/<m>/reviews/*.md` (Codex reviews of Claude's miner code, lane-bound) and `research/reviews/*.md`
(Claude reviews of Codex tooling) are not listed one by one; `harness/check.py` skips those folders.

Old paths: `notes/*.md` are symlinks to the files above until the transition ends (`exec-plans/tech-debt.md` item 1).
Write to the `docs/` path; never replace a `notes/` symlink with a real file.

Public export: rows for private documents are omitted.
