---
name: oro-cross-review
description: Independent review in the ORO SN15 repo of a change made by the other tool (Claude Code reviews Codex's work and vice versa) - miner code diffs vs the parent, gate evidence, ops script changes - respecting the one-miner-per-session rule. Use when asked to review, double-check or audit work, or before a change counts as submit-gate evidence.
---

# Cross-review (the tool that did not write the change reviews it)

Default direction (user decision R1): Codex reviews Claude's miner code; Claude reviews Codex's ops/harness changes.

Scope first: a review of miner code binds this session to that miner (guard R6). Review one miner per session.

1. Find the change: the plan's progress log / handoff names the files and commits. `git log --format='%h %s' -- <paths>`
   and `git show <commit> -- <paths>` (always with a pathspec: an unscoped diff can print both miners' code).
2. Check, in this order, and write each finding with file:line and a concrete failure scenario:
   - **Ban risks** (AGENTS.md rule 4): hardcoded task/product/world ids, lookup tables of units/attributes/products/synonyms,
     suite text, wall-clock/env/validator-dependent branches, obfuscation. `ops/static_check.py` catches some; read the rest.
   - **Contract**: single file, sync `agent_main(problem_data)`, one tool call per step, imports allowed, <= 1 MB, no tool-name assumptions.
   - **Cost**: per-task spend governor still caps at the hard stop; no new unbounded loops of LLM calls.
   - **Correctness**: the change does what the plan says; failure paths (tool errors, empty results, confusion replies) handled.
   - **Evidence**: gate numbers in `docs/ops/submissions.md` match the run dirs (`ops/local_report.py compare` re-run is free).
   - **Separation**: nothing that looks copied from the other miner (`ops/similarity.py` sibling numbers, not reading its code).
3. Write the review to `docs/miners/<m>/reviews/<YYYY-MM-DD>-<slug>.md` (miner code) or `docs/research/reviews/<date>-<slug>.md`
   (ops/harness changes): verdict (ok / changes needed / blocker), findings ranked by severity, each with an id (R-1, R-2...).
   Add a board row `apply review <file>` owned by the author. Codex never edits miner code (guard R9): Claude applies the
   fixes and answers each finding in the review file (fixed / won't fix + why).
4. Tools: Codex can run `codex review`; Claude Code has `/code-review`. Their output is input to this checklist, not a substitute.
