#!/usr/bin/env python3
"""Shared PreToolUse guard for Claude Code AND Codex (one rule set, two harnesses).

Wired in:  .claude/settings.json  -> python3 "$CLAUDE_PROJECT_DIR/harness/guard.py" --tool claude
           .codex/hooks.json      -> python3 /home/icdi/Documents/ORO/harness/guard.py --tool codex
Protocol:  hook JSON on stdin (tool_name, tool_input, session_id); exit 0 = allow, exit 2 + stderr = block.
Self-test: python3 harness/test_guard.py

Mechanises AGENTS.md hard rules that a regex can see (it is a seatbelt, not a sandbox):
  R1 secrets       never touch wallet files (~/.bittensor) or any .env
  R2 chain/funds   no btcli register/regen/transfer/stake/...; no `oro inference connect`
  R3 submit        `oro submit` only when the agent file's sha256[:12] is already in docs/ops/submissions.md (gate evidence first)
  R4 upstream      oro/ is read-only (git pull/fetch only)
  R5 untrusted     downloaded agents (agents/baselines/, data/code/) never run on the host (Docker runner only)
  R6 miner lanes   one session = one miner: a session that touched icdi's unreleased code/notes cannot touch tosky's, and
                   vice versa (rule: never copy unpublished code/prompts between hotkeys). Metric-only tools are exempt.
  R7 harness state harness/state/ is written by this guard only
  R8 push          no raw `git push`; harness/publish.py is the only way out (public-safe subset)
  R9 roles         Codex never writes miner code (agents/icdi|tosky|tests): Claude Code builds both miners
  R10 sign-off     a 'Verified-by: <tool>' line in the submissions log is written by that tool only
  R3 also needs    'Verified-by: codex ... <sha12> ... PASS' or 'User-override: <sha12>' (two-person rule)
Every block message says what to do instead. Internal errors fail OPEN with a loud warning (logged to harness/state/).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "harness" / "state"
SUBMISSIONS = [ROOT / "docs" / "ops" / "submissions.md"]
MINERS = ("icdi", "tosky")

# paths that carry a miner's UNRELEASED code, prompts or design (repo-relative regexes)
LANE_PATTERNS = {
    m: re.compile(
        rf"(?:^|[\s'\"=:(/])(?:agents/{m}(?:/|\b)|agents/tests/{m}[\w.-]*|docs/miners/{m}(?:/|\b)|notes/[\w-]*{m}[\w.-]*|logs/{m}[\w.-]*\.py)"
    )
    for m in MINERS
}
# programs that only emit metrics / file facts about agent files (no code or prompt text reaches the session)
METRIC_ONLY = re.compile(
    r"^(?:\S*/)?(?:ops/(?:static_check|similarity|local_report|spend)\.py|ops/local_test\.sh|"
    r"sha256sum|md5sum|ls|wc|stat|du|file|test|\[|cmp)$"
)
PY = re.compile(r"^(?:\S*/)?python[\d.]*$")
SHELL = re.compile(r"^(?:\S*/)?(?:ba|z|da)?sh$")
WRITE_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit", "apply_patch", "ApplyPatch", "write_file", "edit_file"}
CONTENT_SEARCH_TOOLS = {"Grep"}


class Block(Exception):
    pass


# ----------------------------------------------------------------------------------------- input parsing
def _strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _strings(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from _strings(v)


def extract(payload: dict):
    """-> (tool_name, command_text, [paths]) from a Claude or Codex hook payload."""
    tool = str(payload.get("tool_name") or payload.get("tool") or "")
    ti = payload.get("tool_input") or payload.get("input") or {}
    if isinstance(ti, str):
        ti = {"input": ti}
    cmd = ti.get("command") if isinstance(ti, dict) else None
    if isinstance(cmd, list):
        # Codex may pass argv, often ["bash", "-lc", "<script>"]
        cmd = cmd[-1] if len(cmd) >= 3 and cmd[1] in ("-c", "-lc") else " ".join(map(str, cmd))
    cmd = cmd if isinstance(cmd, str) else ""
    paths = []
    if isinstance(ti, dict):
        for k in ("file_path", "path", "notebook_path", "filePath"):
            v = ti.get(k)
            if isinstance(v, str) and v:
                paths.append(v)
    for s in _strings(ti):  # apply_patch bodies (Codex) carry their own file headers
        paths += re.findall(r"^\*\*\* (?:Add|Update|Delete) File: (.+)$", s, re.M)
        paths += re.findall(r"^\*\*\* Move to: (.+)$", s, re.M)
    if cmd.lstrip().startswith("apply_patch"):
        tool = tool or "apply_patch"
    return tool, cmd, paths


def rel(p: str) -> str:
    """Repo-relative POSIX path if inside the repo, else the expanded absolute path."""
    p = os.path.expanduser(p.strip().strip("'\""))
    ap = Path(p) if os.path.isabs(p) else (Path.cwd() / p)
    try:
        return ap.resolve().relative_to(ROOT).as_posix()
    except (ValueError, OSError):
        return ap.as_posix()


def segments(cmd: str):
    """Split a shell command into simple-command token lists (best effort; never raises)."""
    parts, buf, q, i = [], [], None, 0
    while i < len(cmd):  # split on unquoted ; | & newline, and at $( / backticks (their bodies are commands too)
        c = cmd[i]
        if q:
            if c == q:
                q = None
            elif c == "\\" and q == '"' and i + 1 < len(cmd):
                buf.append(c)
                i += 1
                c = cmd[i]
            buf.append(c)
        elif c in "'\"":
            q = c
            buf.append(c)
        elif c in ";|&\n`" or (c == "$" and cmd[i + 1:i + 2] == "("):
            parts.append("".join(buf))
            buf = []
            if c == "$":
                i += 1
        else:
            buf.append(c)
        i += 1
    parts.append("".join(buf))
    out = []
    for part in parts:
        part = part.strip().rstrip(")")
        if not part:
            continue
        if part.startswith("(") or part.startswith("{"):
            part = part[1:].strip()
        if not part:
            continue
        try:
            toks = shlex.split(part, comments=False)
        except ValueError:
            toks = part.split()
        while toks and re.match(r"^\w+=", toks[0]):  # VAR=x prefix
            toks = toks[1:]
        while toks and toks[0] in ("sudo", "env", "nohup", "time", "exec", "command", "builtin", "(", "{"):
            toks = toks[1:]
        if toks:
            out.append(toks)
    return out


# ----------------------------------------------------------------------------------------- rules
SECRET = re.compile(r"\.bittensor\b|(?<![\w.-])(?:[\w./~${}-]*/)?\.env(?![\w-])|\bmnemonic\b", re.I)


def r1_secrets(cmd, paths):
    for text in [cmd, *paths]:
        if text and SECRET.search(text):
            raise Block(
                "R1 secrets: wallet files (~/.bittensor), .env files and mnemonics are never read, printed, copied or moved "
                "(AGENTS.md hard rule 1). Refer to wallets by name (--wallet-name icdi_oro --wallet-hotkey icdi|tosky). "
                "If a script needs the runner's .env, use ops/local_test.sh, which passes it to Docker without reading it."
            )


BTCLI_BAD = re.compile(
    r"\b(?:register|regen\w*|transfer|stake|unstake|swap\w*|new[_-]?coldkey|new[_-]?hotkey|create|set[_-]?weights|"
    r"burn\w*|associate\w*|move|faucet|sign|commit|reveal|root)\b"
)


def r2_chain(segs):
    for t in segs:
        prog = os.path.basename(t[0])
        if prog == "btcli" and BTCLI_BAD.search(" ".join(t[1:])):
            raise Block(
                "R2 chain/funds: btcli register/regen/transfer/stake/... is never run by an agent (AGENTS.md hard rule 1). "
                "Write the exact btcli command for the user instead. Read-only btcli (overview, show) needs the user's approval."
            )
        if prog == "oro" and t[1:3] == ["inference", "connect"]:
            raise Block("R2: `oro inference connect` is run by the user only (AGENTS.md hard rule 2). Ask the user.")


def r3_submit(segs):
    for t in segs:
        if os.path.basename(t[0]) != "oro" or len(t) < 2 or t[1] != "submit":
            continue
        f = None
        for i, a in enumerate(t):
            if a == "--agent-file" and i + 1 < len(t):
                f = t[i + 1]
            elif a.startswith("--agent-file="):
                f = a.split("=", 1)[1]
        if not f:
            raise Block("R3 submit: `oro submit` needs an explicit --agent-file (and the gate evidence in docs/ops/submissions.md).")
        fp = Path(os.path.expanduser(f))
        fp = fp if fp.is_absolute() else Path.cwd() / fp
        if not fp.is_file():
            raise Block(f"R3 submit: agent file {f} does not exist.")
        sha12 = hashlib.sha256(fp.read_bytes()).hexdigest()[:12]
        logs = "".join(p.read_text(errors="replace") for p in SUBMISSIONS if p.exists())
        if sha12 not in logs:
            raise Block(
                f"R3 submit gate: sha256 {sha12} of {f} is not in docs/ops/submissions.md. Run the gate "
                "(skill oro-submit-gate: static check, local non-inferiority, spend, similarity, cooldown), write the evidence "
                "block with this sha256 and the exact command FIRST, then submit (AGENTS.md hard rule 3)."
            )
        verified = re.search(rf"Verified-by:\s*codex\b[^\n]*{sha12}[^\n]*\bPASS\b", logs, re.I)
        override = re.search(rf"User-override:\s*{sha12}", logs)
        if not (verified or override):
            raise Block(
                f"R3 two-person rule: {sha12} has evidence but no independent verification. Add a board row in harness/BOARD.md "
                f"(owner codex: 'verify <hotkey> {sha12}'); Codex re-checks the gate (skill oro-verify-gate) and writes "
                f"'Verified-by: codex <date> sha256 {sha12} ... PASS'. If the user waives it (e.g. deadline), write "
                f"'User-override: {sha12} <date> <the user's words>' in the log."
            )


WRITE_PROGS = {"rm", "mv", "cp", "touch", "mkdir", "rmdir", "tee", "truncate", "chmod", "chown", "ln", "patch", "install", "rsync"}
GIT_RO = {"pull", "fetch", "status", "log", "show", "diff", "rev-parse", "branch", "remote", "describe", "ls-files", "blame", "grep", "config"}


def _is_upstream(p: str) -> bool:
    return rel(p) == "oro" or rel(p).startswith("oro/")


def _redirect_targets(cmd: str):
    return re.findall(r"(?<![0-9&<])>>?\s*([^\s;|&<>]+)", cmd)


def write_targets(tool, cmd, segs, paths):
    """Repo-relative paths this call writes (write tools, redirects, cp/mv/tee/rm/..., sed -i). Best effort."""
    out = [rel(p) for p in paths] if tool in WRITE_TOOLS else []
    out += [rel(p) for p in _redirect_targets(cmd)]
    for t in segs:
        prog = os.path.basename(t[0])
        args = [a for a in t[1:] if not a.startswith("-")]
        if prog in WRITE_PROGS:
            out += [rel(a) for a in (args[-1:] if prog in ("cp", "mv", "ln", "install", "rsync") else args)]
        if prog == "sed" and any(a.startswith("-i") or a == "--in-place" for a in t[1:]):
            out += [rel(a) for a in args[1:]]
    return out


MINER_CODE = re.compile(r"^agents/(?:icdi|tosky|tests)/")


def r8_push(segs):
    for t in segs:
        if os.path.basename(t[0]) == "git" and "push" in t[1:4]:
            raise Block(
                "R8 push: agents never run `git push`. The only way out is `python3 harness/publish.py --push` (allowlisted, "
                "leak-scanned export of the public-safe subset to the PUBLIC GitHub repo), and only when the user asks. "
                "Private main never leaves this machine (a pre-push hook also refuses it)."
            )


def r9_roles(tool_flag, tool, cmd, segs, paths):
    """Roles (user decision R1, 2026-12-11): Claude Code builds both miners; Codex never writes miner code."""
    if tool_flag != "codex":
        return
    if any(MINER_CODE.match(p) for p in write_targets(tool, cmd, segs, paths)):
        raise Block(
            "R9 roles: miner code under agents/icdi, agents/tosky, agents/tests is built by Claude Code only (user decision R1). "
            "Write your findings as a review in docs/miners/<m>/reviews/ (or a board row in harness/BOARD.md) and Claude applies them."
        )


SIGNOFF = re.compile(r"Verified-by:\s*(\w+)", re.I)


def r10_signoff(tool_flag, tool, cmd, payload):
    """Nobody writes the other tool's gate sign-off line into the submissions log."""
    ti = payload.get("tool_input") or {}
    targets_log = any(rel(p).endswith("docs/ops/submissions.md") or rel(p).endswith("notes/submissions.md")
                      for p in extract(payload)[2]) or "submissions.md" in cmd
    if not targets_log:
        return
    texts = [cmd] + [s for k, s in (ti.items() if isinstance(ti, dict) else []) if k in ("content", "new_string") and isinstance(s, str)]
    texts += [e.get("new_string", "") for e in (ti.get("edits") or []) if isinstance(e, dict)] if isinstance(ti, dict) else []
    texts += [s for s in _strings(ti) if s.startswith("*** Begin Patch")]
    for t in texts:
        for m in SIGNOFF.finditer(t or ""):
            if m.group(1).lower() != tool_flag:
                raise Block(
                    f"R10 sign-off: a 'Verified-by: {m.group(1)}' line can only be written by {m.group(1)} itself. "
                    "Ask for verification with a board row in harness/BOARD.md (owner codex, task 'verify <hotkey> <sha12>'); "
                    "if the user waives it, write 'User-override: <sha12> <date> <the user's words>' instead."
                )


def r4_upstream(tool, cmd, segs, paths):
    msg = ("R4 upstream: oro/ is the read-only upstream checkout (AGENTS.md layout). Only `git -C oro pull|fetch` and reads. "
           "Put our files in ops/, agents/, research/ or docs/.")
    if tool in WRITE_TOOLS and any(_is_upstream(p) for p in paths):
        raise Block(msg)
    if any(_is_upstream(p) for p in _redirect_targets(cmd)):
        raise Block(msg)
    for t in segs:
        prog = os.path.basename(t[0])
        args = [a for a in t[1:] if not a.startswith("-")]
        if prog in WRITE_PROGS:
            targets = args[-1:] if prog in ("cp", "mv", "ln", "install", "rsync") else args
            if any(_is_upstream(a) for a in targets):
                raise Block(msg)
        if prog == "sed" and any(a.startswith("-i") or a == "--in-place" for a in t[1:]) and any(_is_upstream(a) for a in args):
            raise Block(msg)
        if prog == "git":
            sub, rest = None, t[1:]
            cdir = None
            while rest:
                if rest[0] == "-C" and len(rest) > 1:
                    cdir, rest = rest[1], rest[2:]
                elif rest[0].startswith("-"):
                    rest = rest[1:]
                else:
                    sub = rest[0]
                    break
            in_up = (cdir is not None and _is_upstream(cdir)) or (cdir is None and rel(".").startswith("oro"))
            if in_up and sub and sub not in GIT_RO:
                raise Block(msg)


UNTRUSTED = re.compile(r"(?:^|[/\s'\"(])(?:agents/baselines|data/code)/")


def r5_untrusted(segs):
    for t in segs:
        if not PY.match(t[0]):
            continue
        args = t[1:]
        while args and args[0].startswith("-") and args[0] not in ("-c", "-m"):
            args = args[1:]
        if args and args[0] not in ("-c", "-m") and UNTRUSTED.search(rel(args[0])):
            raise Block(
                "R5 untrusted code: downloaded/public agents run ONLY in the Docker runner (ops/local_test.sh). "
                "On the host, inspect them with ast/grep/similarity tools; never import or execute them (AGENTS.md hard rule 5)."
            )
        if args and args[0] == "-c" and len(args) > 1 and UNTRUSTED.search(args[1]) and re.search(r"\b(import|exec|runpy|run_path)\b", args[1]):
            raise Block("R5 untrusted code: do not import/exec agents/baselines or data/code on the host; use the Docker runner.")


def lanes_in(text: str):
    return {m for m, rx in LANE_PATTERNS.items() if rx.search(" " + text)}


def touched_lanes(tool, cmd, segs, paths, ti):
    lanes = set()
    for p in paths:
        lanes |= lanes_in(rel(p))
    for t in segs:
        if METRIC_ONLY.match(t[0]) or ((PY.match(t[0]) or SHELL.match(t[0])) and len(t) > 1 and METRIC_ONLY.match(t[1])):
            continue
        lanes |= lanes_in(" ".join(t))
    if tool in CONTENT_SEARCH_TOOLS and isinstance(ti, dict) and ti.get("output_mode") == "content":
        scope = rel(ti.get("path") or ".")
        if scope in (".", "", "agents", "docs", "docs/miners", "logs", "notes") and not lanes:
            if not ti.get("glob") and not ti.get("type"):
                raise Block(
                    "R6 miner lanes: a content search over the whole repo/agents/docs mixes icdi and tosky unreleased text. "
                    "Search one miner (path agents/icdi or agents/tosky, docs/miners/<m>) or shared dirs (ops, research, docs/ops), "
                    "or use output_mode files_with_matches first."
                )
    return lanes


def _session_file(tool_flag, payload):
    sid = str(payload.get("session_id") or payload.get("conversation_id") or payload.get("thread_id") or f"ppid{os.getppid()}")
    sid = re.sub(r"[^\w.-]", "_", sid)[:80]
    return STATE / "sessions" / f"{tool_flag}-{sid}.json"


def r6_lanes(tool_flag, payload, lanes):
    if not lanes:
        return
    if len(lanes) > 1:
        raise Block(
            "R6 miner lanes: this call touches BOTH icdi and tosky unreleased files. Never mix them in one session "
            "(rule: never copy unpublished code/prompts between hotkeys). Compare them only with metric tools "
            "(ops/similarity.py, ops/static_check.py, sha256sum, wc)."
        )
    sf = _session_file(tool_flag, payload)
    lane = next(iter(lanes))
    bound = None
    if sf.exists():
        try:
            bound = json.loads(sf.read_text()).get("miner")
        except (OSError, ValueError):
            bound = None
    if bound and bound != lane:
        raise Block(
            f"R6 miner lanes: this session is bound to miner '{bound}' (it has seen {bound}'s unreleased code/notes). "
            f"Work on '{lane}' needs a FRESH session (Claude Code or Codex). Write a handoff (skill oro-handoff) if needed. "
            "Do not try to unbind the session yourself; only the user can (python3 harness/guard.py unbind ...)."
        )
    if not bound:
        sf.parent.mkdir(parents=True, exist_ok=True)
        sf.write_text(json.dumps({"miner": lane, "tool": tool_flag, "since": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                  "cwd": os.getcwd()}))


def r7_state(tool, cmd, segs, paths):
    # only real write targets count (a heredoc that merely mentions the folder is fine)
    hit = any(p.startswith("harness/state") for p in write_targets(tool, cmd, segs, paths))
    if re.search(r"harness/guard\.py\s+unbind", cmd):
        hit = True
    if hit:
        raise Block("R7: harness/state/ (session lane bindings, guard log) is written by the guard only; ask the user if a binding is wrong.")


# ----------------------------------------------------------------------------------------- driver
def evaluate(payload: dict, tool_flag: str) -> None:
    tool, cmd, paths = extract(payload)
    segs = segments(cmd) if cmd else []
    ti = payload.get("tool_input") or {}
    r1_secrets(cmd, paths)
    r2_chain(segs)
    r7_state(tool, cmd, segs, paths)
    r8_push(segs)
    r10_signoff(tool_flag, tool, cmd, payload)
    r3_submit(segs)
    r4_upstream(tool, cmd, segs, paths)
    r9_roles(tool_flag, tool, cmd, segs, paths)
    r5_untrusted(segs)
    r6_lanes(tool_flag, payload, touched_lanes(tool, cmd, segs, paths, ti))


def _log(kind, tool_flag, payload, msg):
    try:
        STATE.mkdir(parents=True, exist_ok=True)
        with open(STATE / "guard.log", "a") as fh:
            tool, cmd, paths = extract(payload)
            fh.write(json.dumps({"t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "kind": kind, "agent": tool_flag,
                                 "tool": tool, "cmd": cmd[:300], "paths": paths[:5], "msg": msg[:300]}) + "\n")
    except Exception:  # noqa: BLE001 - logging must never break the hook
        pass


def main(argv):
    if len(argv) >= 2 and argv[1] == "unbind":  # human use only (agents are blocked by R7)
        for f in (STATE / "sessions").glob("*.json"):
            if len(argv) < 3 or argv[2] in f.name:
                print("removed", f.name)
                f.unlink()
        return 0
    if len(argv) >= 2 and argv[1] == "sessions":
        for f in sorted((STATE / "sessions").glob("*.json")):
            print(f.name, f.read_text())
        return 0
    tool_flag = argv[argv.index("--tool") + 1] if "--tool" in argv else "unknown"
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw) if raw.strip() else {}
    except ValueError:
        payload = {}
    try:
        evaluate(payload, tool_flag)
    except Block as b:
        _log("block", tool_flag, payload, str(b))
        print(f"BLOCKED by harness/guard.py: {b}", file=sys.stderr)
        return 2
    except Exception as e:  # noqa: BLE001 - fail open, loudly
        _log("error", tool_flag, payload, repr(e))
        print(f"harness/guard.py internal error (allowed, please report): {e!r}", file=sys.stderr)
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
