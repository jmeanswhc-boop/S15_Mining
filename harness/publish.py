#!/usr/bin/env python3
"""Publish the PUBLIC-SAFE subset of this repo to github.com/jmeanswhc-boop/S15_Mining (a PUBLIC repo).

    python3 harness/publish.py            # build + leak-scan + commit to local branch `public` (no network)
    python3 harness/publish.py --push     # ... and push `public` -> remote `public` main   (only when the user asks)
    python3 harness/publish.py --list     # show what would be exported

User decision P1 (2026-12-11, docs/decisions.md): the GitHub repo is public, so only harness/tooling and shared docs go out.
Private and never exported: agents/ (all miner code, candidates, baselines), docs/miners/, docs/strategy/, docs/research/,
docs/decisions.md, docs/ops/submissions.md, docs/ops/setup-env.md, docs/ops/chain-facts.md, active exec plans,
harness/STATUS.md, handoffs, research/out/, data/, logs/.

How it stays safe:
- ALLOWLIST below, read from the committed HEAD (uncommitted work is never exported).
- leak scan of every exported file (emails, keys, SS58 addresses, UUIDs, full hashes, agent code, big files): any hit aborts.
- `public` is an orphan branch with its own history (private `main` commits never reach GitHub); author = GitHub noreply.
- .git/hooks/pre-push (installed here) refuses any push except refs/heads/public, and any history containing main's commits.
- harness/guard.py R8 blocks a raw `git push` by an agent; this script is the only way out.
Adding a path to ALLOWLIST that holds miner code, strategy or research results needs the user's OK.
"""
from __future__ import annotations

import io
import os
import re
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REMOTE_NAME = "public"
REMOTE_URL = "git@github.com:jmeanswhc-boop/S15_Mining.git"
BRANCH = "public"
AUTHOR = ("jmeanswhc-boop", "358070826+jmeanswhc-boop@users.noreply.github.com")

ALLOWLIST = [
    "AGENTS.md", "CLAUDE.md", ".gitignore",
    ".agents/skills/", ".claude/skills", ".claude/settings.json", ".codex/",
    "harness/README.md", "harness/guard.py", "harness/test_guard.py", "harness/claim.py", "harness/check.py",
    "harness/publish.py", "harness/handoffs/README.md",
    "ops/", "research/*.py",
    "docs/ARCHITECTURE.md", "docs/platform/oro-rules.md", "docs/ops/runbook.md",
    "docs/exec-plans/README.md", "docs/exec-plans/tech-debt.md", "docs/exec-plans/completed/2026-12-11-harness-adoption.md",
]
DENY = re.compile(r"(^|/)(agents|data|logs|notes)/|(^|/)\.env|__pycache__|\.pyc$|research/out/")
MAX_BYTES = 200_000

LEAKS = [
    ("email address", re.compile(r"[\w.+-]+@(?!users\.noreply\.github\.com)[\w-]+\.[\w.-]+"), re.compile(r"noreply@anthropic\.com|git@github\.com")),
    ("OpenRouter key", re.compile(r"sk-or-v1-[0-9a-f]{16,}"), None),
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY"), None),
    ("SS58 address", re.compile(r"\b5[1-9A-HJ-NP-Za-km-z]{47}\b"), None),
    ("UUID (agent/version id)", re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b"), None),
    ("full hash (file sha256)", re.compile(r"\b[0-9a-f]{40,}\b"), None),
    ("miner agent code", re.compile(r"^def agent_main\(", re.M), None),
]


def git(*args, env=None, inp=None):
    r = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, env=env, input=inp)
    if r.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} failed: {r.stderr.decode(errors='replace')}")
    return r.stdout


def selected_files():
    files = git("ls-files", "-z", "--with-tree=HEAD").decode().split("\0")
    out = []
    for f in filter(None, files):
        if DENY.search(f):
            continue
        for a in ALLOWLIST:
            if f == a or (a.endswith("/") and f.startswith(a)) or ("*" in a and Path(f).match(a)):
                out.append(f)
                break
    return sorted(out)


def public_readme():
    return """# S15_Mining: harness for an ORO (Bittensor SN15) mining workspace

Public subset of a private working repo: the **agent harness** that lets Claude Code and Codex work on one project
together (instructions map, shared skills, a PreToolUse guard for both tools, claims, lint), plus the ops tooling
(public-API collector, Docker local-test wrapper, static/similarity checks, spend cap).

Not included (private): miner agent code, strategy, research results, submission logs, live status.
Paths in the docs that point at those files are intentionally absent here.

Start with `AGENTS.md` (the map), then `harness/README.md` (how the two tools cooperate) and `docs/ARCHITECTURE.md`.
"""


def filtered_docs_index(included):
    src = git("show", "HEAD:docs/README.md").decode()
    keep = []
    for line in src.splitlines():
        m = re.match(r"^\|\s*`([^`]+\.md)`", line)
        if m and f"docs/{m.group(1)}" not in included:
            continue
        keep.append(line)
    keep.append("\nPublic export: rows for private documents are omitted.")
    return "\n".join(keep) + "\n"


def build(tmp: Path):
    files = selected_files()
    data = git("archive", "--format=tar", "HEAD", "--", *files)
    with tarfile.open(fileobj=io.BytesIO(data)) as tf:
        tf.extractall(tmp, filter="tar")
    (tmp / "README.md").write_text(public_readme())
    (tmp / "docs").mkdir(exist_ok=True)
    (tmp / "docs" / "README.md").write_text(filtered_docs_index(set(files)))
    return files + ["README.md", "docs/README.md"]


def scan(tmp: Path, files):
    hits = []
    for f in files:
        p = tmp / f
        if p.is_symlink() or not p.is_file():
            continue
        if p.stat().st_size > MAX_BYTES:
            hits.append(f"{f}: {p.stat().st_size} bytes > {MAX_BYTES} (agent-sized file)")
            continue
        text = p.read_text(errors="replace")
        for label, rx, ok in LEAKS:
            for m in rx.finditer(text):
                if ok and ok.search(m.group(0)):
                    continue
                line = text.count("\n", 0, m.start()) + 1
                hits.append(f"{f}:{line}: {label}: {m.group(0)[:60]}")
    return hits


def commit(tmp: Path):
    env = dict(os.environ)
    env["GIT_INDEX_FILE"] = str(tmp.parent / "publish.index")
    env["GIT_WORK_TREE"] = str(tmp)
    subprocess.run(["git", "-C", str(ROOT), "--work-tree", str(tmp), "add", "-A", "."], env=env, check=True, capture_output=True)
    tree = git("write-tree", env=env).decode().strip()
    parent = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "-q", "--verify", f"refs/heads/{BRANCH}"], capture_output=True)
    pargs = []
    if parent.returncode == 0:
        p = parent.stdout.decode().strip()
        if git("rev-parse", f"{p}^{{tree}}").decode().strip() == tree:
            print(f"no change since the last export ({p[:10]})")
            return p
        pargs = ["-p", p]
    env.update(GIT_AUTHOR_NAME=AUTHOR[0], GIT_AUTHOR_EMAIL=AUTHOR[1], GIT_COMMITTER_NAME=AUTHOR[0], GIT_COMMITTER_EMAIL=AUTHOR[1])
    msg = ("Publish public-safe export of the harness and ops tooling\n\n"
           "Generated by harness/publish.py from the private working repo (allowlist + leak scan).\n\n"
           "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\n").encode()
    sha = git("commit-tree", tree, *pargs, env=env, inp=msg).decode().strip()
    git("update-ref", f"refs/heads/{BRANCH}", sha)
    print(f"committed {sha[:10]} on local branch {BRANCH}")
    return sha


PRE_PUSH = """#!/bin/sh
# installed by harness/publish.py: only the sanitized `public` branch may leave this machine.
main=$(git rev-parse -q --verify refs/heads/main)
while read lref lsha rref rsha; do
  if [ "$lref" != "refs/heads/public" ]; then
    echo "pre-push: refusing to push $lref (only refs/heads/public, via harness/publish.py --push)" >&2; exit 1
  fi
  if [ -n "$main" ] && git merge-base --is-ancestor "$main" "$lsha" 2>/dev/null; then
    echo "pre-push: refusing: the pushed history contains private main commits" >&2; exit 1
  fi
done
exit 0
"""


def setup_remote():
    hook = ROOT / ".git" / "hooks" / "pre-push"
    if not hook.exists() or hook.read_text() != PRE_PUSH:
        hook.write_text(PRE_PUSH)
        hook.chmod(0o755)
        print("installed .git/hooks/pre-push")
    remotes = git("remote").decode().split()
    if REMOTE_NAME not in remotes:
        git("remote", "add", REMOTE_NAME, REMOTE_URL)
        print(f"added remote {REMOTE_NAME} -> {REMOTE_URL}")
    git("config", f"remote.{REMOTE_NAME}.push", f"refs/heads/{BRANCH}:refs/heads/main")


def main():
    files = selected_files()
    if "--list" in sys.argv:
        print("\n".join(files + ["README.md (generated)", "docs/README.md (filtered)"]))
        return 0
    with tempfile.TemporaryDirectory(prefix="oro-publish-") as d:
        tmp = Path(d) / "tree"
        tmp.mkdir()
        exported = build(tmp)
        hits = scan(tmp, exported)
        if hits:
            print("LEAK SCAN FAILED: nothing committed or pushed. Fix the source on main (or drop the file from ALLOWLIST):")
            print("\n".join("  " + h for h in hits))
            return 1
        print(f"leak scan clean: {len(exported)} files")
        commit(tmp)
    setup_remote()
    if "--push" in sys.argv:
        r = subprocess.run(["git", "-C", str(ROOT), "push", REMOTE_NAME, f"refs/heads/{BRANCH}:refs/heads/main"])
        return r.returncode
    print(f"not pushed (run with --push when the user asks). Review: git show --stat {BRANCH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
