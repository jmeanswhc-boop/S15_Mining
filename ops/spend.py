#!/usr/bin/env python
"""Cumulative local-test spend ledger with a HARD cap (user decision 2026-12-09: total testing cost <= $20).

  ops/spend.py status                 spent so far (sum over every run directory listed in logs/local/*/manifest.txt)
  ops/spend.py check --planned USD    exit 5 if spent + planned would exceed the cap (no --yes override: raising the cap is the user's call)

The cap is cumulative and includes the baseline runs made before the decision (read conservatively).
Cap lives in ops/spend_cap.json; extra spend not visible in run dirs (e.g. aborted seeds) goes in logs/local/spend_adjust.json {"extra_usd": x}.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from local_report import parse_manifest, run_cost  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CAP_FILE = ROOT / "ops" / "spend_cap.json"
ADJ_FILE = ROOT / "logs" / "local" / "spend_adjust.json"


def cap() -> float:
    return float(json.loads(CAP_FILE.read_text())["cap_usd"])


def spent():
    seen, rows, total = set(), [], 0.0
    for m in sorted((ROOT / "logs" / "local").glob("*/manifest.txt")):
        sub = 0.0
        for _seed, (_rc, rd) in parse_manifest(m.parent).items():
            if not rd or rd in seen:
                continue
            seen.add(rd)
            c = run_cost(Path(rd))
            if c:
                sub += c["usd"]
        rows.append((m.parent.name, sub))
        total += sub
    extra = 0.0
    if ADJ_FILE.exists():
        extra = float(json.loads(ADJ_FILE.read_text()).get("extra_usd", 0.0))
    return total + extra, rows, extra


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    c = sub.add_parser("check")
    c.add_argument("--planned", type=float, required=True)
    a = ap.parse_args()
    total, rows, extra = spent()
    limit = cap()
    if a.cmd == "status":
        for name, usd in rows:
            print(f"  {name:48s} ${usd:7.3f}")
        if extra:
            print(f"  {'(adjustment)':48s} ${extra:7.3f}")
        print(f"spent ${total:.3f} of ${limit:.2f} cap; remaining ${limit - total:.3f}")
        return
    after = total + a.planned
    print(f"spend guard: spent ${total:.3f} + planned ${a.planned:.3f} = ${after:.3f} (cap ${limit:.2f}, remaining ${limit - total:.3f})")
    if after > limit:
        print("REFUSED: this would exceed the user's testing cap. Ask the user; do not work around it.", file=sys.stderr)
        sys.exit(5)


if __name__ == "__main__":
    main()
