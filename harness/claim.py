#!/usr/bin/env python3
"""Claims board shared by Claude Code and Codex sessions: who is working on what, right now.

    python3 harness/claim.py list
    python3 harness/claim.py take miner:tosky --by codex --note "tosky v2 fix round 3" [--ttl 4h]
    python3 harness/claim.py release miner:tosky --by codex
    python3 harness/claim.py check miner:tosky            # exit 1 if held by someone (prints holder)

A claim is one file in harness/claims/ created atomically (O_EXCL), so two sessions cannot both take it.
Expired claims (past --ttl) may be taken over; the takeover is printed. Claims are local, not committed.
Scopes in use (AGENTS.md "Working together"):
  miner:icdi  miner:tosky      editing that miner's code/notes (also binds your session to it: harness/guard.py R6)
  submit:icdi submit:tosky     running the submit gate + `oro submit`/`oro pin` for that hotkey
  data                         ops/refresh.sh / collect.py (also flock-protected)
  ops:<file>                   editing a shared script in ops/ or research/
  docs:<file>                  rewriting a shared doc (appends to logs need no claim)
The Docker runner needs no claim: ops/local_test.sh holds logs/local/.runner.lock while it runs.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIR = ROOT / "harness" / "claims"


def _ttl(s: str) -> int:
    m = re.fullmatch(r"(\d+)([mhd])", s)
    if not m:
        raise SystemExit(f"bad --ttl {s!r} (use 30m, 4h, 1d)")
    return int(m.group(1)) * {"m": 60, "h": 3600, "d": 86400}[m.group(2)]


def _file(scope: str) -> Path:
    if not re.fullmatch(r"[a-z]+(:[\w./-]+)?", scope):
        raise SystemExit(f"bad scope {scope!r} (e.g. miner:icdi, submit:tosky, data, ops:local_test.sh)")
    return DIR / (scope.replace(":", "__").replace("/", "_") + ".json")


def _read(f: Path):
    try:
        return json.loads(f.read_text())
    except (OSError, ValueError):
        return None


def _iso(t: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(t))


def take(scope, by, note, ttl):
    DIR.mkdir(parents=True, exist_ok=True)
    f = _file(scope)
    now = time.time()
    cur = _read(f)
    if cur and cur.get("expires", 0) > now:
        print(f"HELD: {scope} by {cur['by']} since {_iso(cur['since'])} until {_iso(cur['expires'])}: {cur.get('note','')}")
        print("Coordinate: read harness/STATUS.md and harness/handoffs/, or pick other work.")
        return 1
    if cur:
        print(f"taking over expired claim {scope} from {cur.get('by')} (expired {_iso(cur.get('expires', 0))})")
        f.unlink(missing_ok=True)
    rec = {"scope": scope, "by": by, "note": note, "since": now, "expires": now + ttl}
    try:
        fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    except FileExistsError:
        print(f"HELD: {scope} was just taken by another session; run `claim.py list`.")
        return 1
    with os.fdopen(fd, "w") as fh:
        json.dump(rec, fh)
    print(f"claimed {scope} for {by} until {_iso(rec['expires'])}")
    return 0


def release(scope, by, force=False):
    f = _file(scope)
    cur = _read(f)
    if not cur:
        print(f"{scope}: not claimed")
        return 0
    if cur.get("by") != by and not force:
        print(f"{scope} is held by {cur.get('by')}, not {by}; use --force only if the user said so")
        return 1
    f.unlink(missing_ok=True)
    print(f"released {scope}")
    return 0


def listing():
    now = time.time()
    rows = sorted((_read(f) or {"scope": f.name}) for f in DIR.glob("*.json")) if DIR.exists() else []
    if not rows:
        print("no claims")
    for r in rows:
        state = "EXPIRED" if r.get("expires", 0) <= now else "active "
        print(f"{state} {r.get('scope', '?'):24} {r.get('by', '?'):7} until {_iso(r.get('expires', 0))}  {r.get('note', '')}")
    return 0


def check(scope):
    cur = _read(_file(scope))
    if cur and cur.get("expires", 0) > time.time():
        print(f"HELD {scope} by {cur['by']}: {cur.get('note', '')}")
        return 1
    print(f"free {scope}")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("take")
    t.add_argument("scope")
    t.add_argument("--by", required=True, choices=["claude", "codex", "user"])
    t.add_argument("--note", required=True)
    t.add_argument("--ttl", default="4h")
    r = sub.add_parser("release")
    r.add_argument("scope")
    r.add_argument("--by", required=True, choices=["claude", "codex", "user"])
    r.add_argument("--force", action="store_true")
    sub.add_parser("list")
    c = sub.add_parser("check")
    c.add_argument("scope")
    a = ap.parse_args()
    if a.cmd == "take":
        return take(a.scope, a.by, a.note, _ttl(a.ttl))
    if a.cmd == "release":
        return release(a.scope, a.by, a.force)
    if a.cmd == "check":
        return check(a.scope)
    return listing()


if __name__ == "__main__":
    sys.exit(main())
