#!/usr/bin/env python3
"""Harness lint: keeps the repo legible and the two-tool setup wired.   python3 harness/check.py [--quick]

Run at the end of every session and before every commit (skill oro-handoff). ERROR = fix before committing;
WARN = read and fix or explain in the handoff. Every message says how to fix it. --quick skips the guard self-test.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ERR, WARN = [], []
PATH_PREFIXES = ("docs/", "ops/", "harness/", "agents/", "research/", ".agents/", ".codex/", ".claude/")
# created at run time or on first use (not errors when absent)
RUNTIME_PATHS = {"harness/claims", "harness/state", "harness/handoffs/archive", "logs/local/.runner.lock", "logs/local/.runner.holder",
                 # planned by a board row (remove from here when the file lands)
                 "ops/gate.py", "harness/status.py"}
CHECKED_MD = ["AGENTS.md", "CLAUDE.md", "docs/README.md", "docs/ARCHITECTURE.md", "docs/ops/runbook.md",
              "docs/exec-plans/README.md", "harness/README.md", "harness/STATUS.md", "harness/handoffs/README.md"]


def err(msg):
    ERR.append(msg)


def warn(msg):
    WARN.append(msg)


def text(rel):
    p = ROOT / rel
    return p.read_text(errors="replace") if p.exists() else ""


def check_entrypoints():
    a = text("AGENTS.md")
    if not a:
        err("AGENTS.md missing: it is the map both tools read. Restore it from git.")
    elif len(a.splitlines()) > 200:
        warn(f"AGENTS.md has {len(a.splitlines())} lines (> 200): move detail into docs/ and link it; keep AGENTS.md a map.")
    c = text("CLAUDE.md")
    if "@AGENTS.md" not in c:
        err("CLAUDE.md must import the shared map with a line '@AGENTS.md' (Claude Code does not read AGENTS.md by itself).")
    if len(c.splitlines()) > 40:
        warn("CLAUDE.md is growing: shared rules belong in AGENTS.md/docs so Codex sees them too; keep only Claude-specific notes.")


def check_docs_index():
    idx = text("docs/README.md")
    listed = set(re.findall(r"^\|\s*`([^`]+\.md)`", idx, re.M))
    actual = {p.relative_to(ROOT / "docs").as_posix() for p in (ROOT / "docs").rglob("*.md")
              if "/reviews/" not in p.relative_to(ROOT / "docs").as_posix()} - {"README.md"}
    for missing in sorted(actual - listed):
        err(f"docs/{missing} is not in the docs/README.md index: add a row (doc | what | lane | status).")
    for stale in sorted(listed - actual):
        err(f"docs/README.md lists {stale}, which does not exist: fix the row (moved plans: active/ -> completed/).")


def _path_tokens(md):
    for tok in re.findall(r"`([^`\s]+)`", md):
        tok = tok.rstrip(".,;:)")
        if tok.startswith(PATH_PREFIXES) and not re.search(r"[<>*{}$]|\.\.\.|YYYY|\|", tok):
            yield tok


def check_paths():
    files = list(CHECKED_MD) + [p.relative_to(ROOT).as_posix() for p in (ROOT / ".agents" / "skills").glob("*/SKILL.md")]
    for f in files:
        for tok in _path_tokens(text(f)):
            if tok.rstrip("/") in RUNTIME_PATHS:
                continue
            here = (ROOT / f).parent
            if not (ROOT / tok).exists() and not (here / tok).exists() and not list(ROOT.glob(tok + "*")):
                err(f"{f}: path `{tok}` does not exist: update the reference (or create the file).")


def check_notes_symlinks():
    nd = ROOT / "notes"
    if not nd.exists():
        return
    for p in sorted(nd.iterdir()):
        if p.is_symlink():
            if not p.resolve().exists():
                err(f"notes/{p.name} is a broken symlink: point it at its docs/ file or remove it.")
        elif p.is_file():
            err(f"notes/{p.name} is a real file, not a transition symlink: someone wrote to an old path. Merge its new content "
                f"into the docs/ file it maps to (see docs/README.md), then restore the symlink.")


def check_skills():
    cs = ROOT / ".claude" / "skills"
    if not (cs.is_symlink() and cs.resolve() == (ROOT / ".agents" / "skills").resolve()):
        err(".claude/skills must be a symlink to ../.agents/skills (one skill set for both tools): ln -s ../.agents/skills .claude/skills")
    for d in sorted((ROOT / ".agents" / "skills").iterdir()):
        sk = d / "SKILL.md"
        if not sk.exists():
            err(f".agents/skills/{d.name}/ has no SKILL.md")
            continue
        m = re.match(r"^---\n(.*?)\n---\n", sk.read_text(), re.S)
        fm = dict(re.findall(r"^(\w+):\s*(.+)$", m.group(1), re.M)) if m else {}
        if fm.get("name") != d.name or not fm.get("description"):
            err(f".agents/skills/{d.name}/SKILL.md: frontmatter needs name: {d.name} and a description (both tools match on it).")


def check_hooks():
    try:
        cs = json.loads(text(".claude/settings.json") or "{}")
        cmds = [h.get("command", "") for e in cs.get("hooks", {}).get("PreToolUse", []) for h in e.get("hooks", [])]
        if not any("harness/guard.py" in c for c in cmds):
            warn("Claude Code: .claude/settings.json has no PreToolUse hook to harness/guard.py, so the guard is inactive for Claude "
                 "(the user applies this change; see harness/README.md).")
    except ValueError:
        err(".claude/settings.json is not valid JSON.")
    try:
        cx = json.loads(text(".codex/hooks.json") or "{}")
        cmds = [h.get("command", "") for e in cx.get("hooks", {}).get("PreToolUse", []) for h in e.get("hooks", [])]
        if not any("harness/guard.py" in c for c in cmds):
            err(".codex/hooks.json must run harness/guard.py --tool codex on PreToolUse.")
    except ValueError:
        err(".codex/hooks.json is not valid JSON.")
    if "harness/state/" not in text(".gitignore") or "harness/claims/" not in text(".gitignore"):
        err(".gitignore must ignore harness/state/ and harness/claims/ (runtime state).")


def check_plans():
    for p in sorted((ROOT / "docs" / "exec-plans" / "active").glob("*.md")):
        head = p.read_text()[:800]
        for field in ("Status:", "Lane:", "Claim:", "Updated:"):
            if field not in head:
                err(f"{p.relative_to(ROOT)}: missing '{field}' header (template: docs/exec-plans/README.md).")
        m = re.search(r"Updated:\s*(\d{4}-\d{2}-\d{2})", head)
        if m and time.time() - time.mktime(time.strptime(m.group(1), "%Y-%m-%d")) > 3 * 86400 and "blocked" not in head.lower():
            warn(f"{p.relative_to(ROOT)}: not updated for > 3 days: update it, or move it to completed/ with the outcome.")


def check_status_and_claims():
    s = text("harness/STATUS.md")
    m = re.search(r"Updated:\s*(\d{4}-\d{2}-\d{2} \d{2}:\d{2})", s)
    if not m:
        err("harness/STATUS.md needs an 'Updated: YYYY-MM-DD HH:MM UTC by <tool>' line.")
    elif time.time() - time.mktime(time.strptime(m.group(1), "%Y-%m-%d %H:%M")) + time.timezone > 36 * 3600:
        warn("harness/STATUS.md is older than 36 h: refresh it (skill oro-daily-cycle / oro-handoff).")
    cd = ROOT / "harness" / "claims"
    for f in cd.glob("*.json") if cd.exists() else []:
        try:
            c = json.loads(f.read_text())
        except ValueError:
            continue
        if c.get("expires", 0) < time.time():
            warn(f"expired claim {c.get('scope')} by {c.get('by')}: release it if it is yours (harness/claim.py release ...).")


BOARD_OWNERS = {"claude", "codex", "user"}
BOARD_LANES = {"icdi", "tosky", "shared"}
BOARD_STATUS = {"todo", "doing", "blocked", "review", "done"}


def check_board():
    b = text("harness/BOARD.md")
    if not b:
        err("harness/BOARD.md missing: it is where Claude, Codex and the user assign work (harness/README.md).")
        return
    ids, section = set(), None
    for line in b.splitlines():
        if line.startswith("## "):
            section = line[3:].strip().lower()
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")] if line.startswith("|") else []
        if len(cells) < 7 or cells[0] in ("id", "") or set(cells[0]) <= {"-"}:
            continue
        rid, task, owner, lane, status = cells[:5]
        where = f"harness/BOARD.md row {rid}"
        if rid in ids:
            err(f"{where}: duplicate id; give the new row the next free id.")
        ids.add(rid)
        if owner not in BOARD_OWNERS:
            err(f"{where}: owner '{owner}' must be one of {sorted(BOARD_OWNERS)}.")
        if lane not in BOARD_LANES:
            err(f"{where}: lane '{lane}' must be one of {sorted(BOARD_LANES)} (one miner per row).")
        if status not in BOARD_STATUS:
            err(f"{where}: status '{status}' must be one of {sorted(BOARD_STATUS)}.")
        if owner == "codex" and lane in ("icdi", "tosky") and re.search(r"\b(build|implement|code|fix)\b", task, re.I) \
                and not re.search(r"\b(review|verify|audit|analy)", task, re.I):
            warn(f"{where}: Codex does not write miner code (decision R1); make it a review/verify row, or give it to claude.")
        if section == "open" and status == "done":
            warn(f"{where}: done rows move to '## Done' at the next morning cycle.")
        if section == "done" and status != "done":
            err(f"{where}: row in '## Done' must have status done.")


def check_guard_selftest():
    r = subprocess.run([sys.executable, str(ROOT / "harness" / "test_guard.py")], capture_output=True, text=True)
    if r.returncode != 0:
        err("harness/test_guard.py fails: fix harness/guard.py before committing.\n" + r.stdout[-800:] + r.stderr[-400:])


def check_git_hygiene():
    r = subprocess.run(["git", "-C", str(ROOT), "ls-files"], capture_output=True, text=True)
    if r.returncode != 0:
        warn("not a git repo (git init was user decision H1).")
        return
    for f in r.stdout.splitlines():
        if re.search(r"(^|/)\.env(\.|$)|\.bittensor/|(^|/)(oro|data|logs)/", f) and not f.startswith("docs/"):
            err(f"tracked file {f} must not be in git (secrets / upstream / data / logs): git rm --cached {f}")


def main():
    check_entrypoints()
    check_docs_index()
    check_paths()
    check_notes_symlinks()
    check_skills()
    check_hooks()
    check_plans()
    check_status_and_claims()
    check_board()
    check_git_hygiene()
    if "--quick" not in sys.argv:
        check_guard_selftest()
    for w in WARN:
        print("WARN ", w)
    for e in ERR:
        print("ERROR", e)
    print(f"harness check: {len(ERR)} error(s), {len(WARN)} warning(s)")
    return 1 if ERR else 0


if __name__ == "__main__":
    sys.exit(main())
