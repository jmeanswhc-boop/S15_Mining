# Handoffs

One file per handoff: `YYYY-MM-DDTHHMMZ-<claude|codex>-<slug>.md`. Write one when you stop with work unfinished, when
the guard's one-miner rule means another session must continue, or when you ask the other tool for a review.
Never put one miner's code or prompt text in a handoff (summaries, paths, sha256s, numbers only).

```markdown
# <slug>
From: <claude|codex> session, <date time UTC>     To: any | claude | codex     Lane: icdi | tosky | shared
Plan: docs/exec-plans/active/<file>.md
## State
<what is done, with evidence paths; what is running; claims still held and why>
## Next
<the next 1-3 concrete steps; what NOT to do>
## Open questions for the user
<if any>
```

Delete nothing here; handoffs older than 14 days may be moved to `harness/handoffs/archive/`.
