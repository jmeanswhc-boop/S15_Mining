# Execution plans

Every multi-step task (a miner version, a tooling change, an investigation that spends money) has a plan file, so that
whichever tool picks the work up next (Claude Code or Codex) can continue from the file alone.

- `active/YYYY-MM-DD-<slug>.md` while in progress; move to `completed/` (git mv) when done or abandoned, with the outcome.
- Plans for a miner hold **summaries only** (scores, decisions, file sha256s): never code or prompt text of that miner,
  so they stay readable from either lane. Design detail goes in `docs/miners/<m>/`.
- The **Progress log** and **Decision log** are append-only; write the tool name on each entry.
- Gaps found along the way that are not fixed now go to `tech-debt.md`.
- `harness/check.py` checks every active plan has the header fields below.

## Template

```markdown
# <title>

Status: active | blocked (<on what>) | done | abandoned
Lane: icdi | tosky | shared
Claim: <scope in harness/claim.py, e.g. miner:tosky>
Updated: YYYY-MM-DD HH:MM UTC by <claude|codex>

## Goal
<one paragraph: what done looks like, and how we will know (which gate/metric)>

## Plan
- [ ] step (owner-agnostic; small enough for one session)

## Progress log (append-only)
- YYYY-MM-DD HH:MM <tool>: what happened, evidence path

## Decision log (append-only)
- YYYY-MM-DD <who>: decision, why (user decisions also go to docs/decisions.md)
```
