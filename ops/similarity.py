#!/usr/bin/env python
"""Plagiarism self-check (a conservative local proxy; the real detector is not public).

Compares the code that is REACHABLE from agent_main (unused padding is ignored by the real check)
and, separately, the prompts (long string literals), against reference agents:

  python ops/similarity.py agents/icdi/agent.py \
      --parent data/code/<champion>.py              # the lineage we fork (needs NOVELTY)
      --sibling agents/tosky/agent.py               # our other hotkey (needs near-zero overlap)
      --against agents/baselines data/code          # public refs: reference agent, released agents

Metrics (candidate C vs reference R)
  code_containment  share of C's reachable AST 6-gram shingles (names/constants erased) found in R
  func_identical    share of C's reachable functions whose normalised AST equals a function of R
  prompt_contain    share of C's prompt word-5-grams found in R's prompts
  novelty           1 - code_containment (what is new relative to R)

Limits used by the gate (user-approved 2026-12-09; see the constants below and docs/strategy/strategy-v3.md section 4)
  parent (declared fork)  func_identical <= 0.60 (aim 0.50), prompt_contain <= 0.40, >= 3,500 reachable lines in new functions
  sibling (other hotkey)  func_identical <= 0.35; functions / prompt 5-grams shared AND in no parent: <= 0.05 / <= 0.10
  other public agents     func_identical <= max(0.50, parent value + 0.05)  (<= 0.35 with --independent)
  size                    <= 920,000 bytes (contract limit 1 MB)
  shingle containment is informational only (unrelated agents already score 0.42-0.78)
Only ast.parse is used: referenced files are never imported or run.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import sys
from pathlib import Path

K = 6
# Gate limits (user-approved 2026-12-09, docs/strategy/strategy-v3.md section 4). Calibrated on the released agents:
# accepted precedents sit at 0.74-0.95 function identity vs a public parent; unrelated agents have ~0 function identity
# but 0.42-0.78 shingle containment (so containment is informational only).
PARENT_FUNC = 0.60          # candidate vs declared parent: share of reachable functions identical to a parent function
PARENT_FUNC_AIM = 0.50
PARENT_PROMPT = 0.40        # prompt 5-gram containment
PARENT_NEW_LINES = 3500     # reachable lines in functions that do not exist in the parent
SIB_FUNC = 0.35             # icdi vs tosky, whole file
SIB_NEW_FUNC = 0.05         # shared functions that are in neither parent
SIB_NEW_PROMPT = 0.10       # shared prompt 5-grams that are in neither parent
MAX_BYTES = 920_000         # agent contract limit is 1 MB; keep headroom


def _reachable(tree: ast.Module):
    defs = {}
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            defs[n.name] = n
    if "agent_main" not in defs:
        return [n for n in tree.body]  # unknown entry: compare everything
    # method names of classes also count as defs reachable by attribute call
    methods = {}
    for n in defs.values():
        if isinstance(n, ast.ClassDef):
            for m in n.body:
                if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    methods.setdefault(m.name, []).append(m)
    seen, stack, out = set(), ["agent_main"], []
    module_assigns = {}
    for n in tree.body:
        if isinstance(n, (ast.Assign, ast.AnnAssign)):
            targets = n.targets if isinstance(n, ast.Assign) else [n.target]
            for t in targets:
                if isinstance(t, ast.Name):
                    module_assigns[t.id] = n
    seen_assign = set()
    while stack:
        name = stack.pop()
        if name in seen:
            continue
        seen.add(name)
        nodes = []
        if name in defs:
            nodes.append(defs[name])
        nodes += methods.get(name, [])
        if name in module_assigns and name not in seen_assign:
            seen_assign.add(name)
            nodes.append(module_assigns[name])
        for node in nodes:
            if node not in out:
                out.append(node)
            for sub in ast.walk(node):
                if isinstance(sub, ast.Name):
                    stack.append(sub.id)
                elif isinstance(sub, ast.Attribute):
                    stack.append(sub.attr)
    return out


def _shape(node, out):
    out.append(type(node).__name__)
    if isinstance(node, ast.Constant):
        out.append("S" if isinstance(node.value, str) else "N")
    elif isinstance(node, (ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.AugAssign)):
        for attr in ("op", "ops"):
            v = getattr(node, attr, None)
            if v is not None:
                out.extend(type(o).__name__ for o in (v if isinstance(v, list) else [v]))
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.Load, ast.Store, ast.Del)):
            continue
        _shape(child, out)


def fingerprint(src: str):
    tree = ast.parse(src)
    nodes = _reachable(tree)
    shingles, func_hashes, prompts = set(), [], []
    func_lines = []   # (hash, lines) of every reachable function / method
    n_func = 0
    for node in nodes:
        seq = []
        _shape(node, seq)
        for i in range(max(0, len(seq) - K + 1)):
            shingles.add(hashlib.md5(" ".join(seq[i:i + K]).encode()).hexdigest()[:12])
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            n_func += 1
            fh = hashlib.md5(" ".join(seq).encode()).hexdigest()
            func_hashes.append(fh)
            func_lines.append((fh, (node.end_lineno or node.lineno) - node.lineno + 1))
        for sub in ast.walk(node):
            if isinstance(sub, ast.Constant) and isinstance(sub.value, str) and len(sub.value.split()) >= 12:
                prompts.append(sub.value)
    words = []
    for p in prompts:
        words.append(re.findall(r"[a-z0-9']+", p.lower()))
    pshingles = set()
    for w in words:
        for i in range(len(w) - 4):
            pshingles.add(" ".join(w[i:i + 5]))
    return {"shingles": shingles, "funcs": func_hashes, "pshingles": pshingles, "func_lines": func_lines,
            "reach_lines": sum(n for _, n in func_lines),
            "n_nodes": sum(1 for _ in nodes), "n_funcs": n_func}


def compare(c, r):
    cont = len(c["shingles"] & r["shingles"]) / max(1, len(c["shingles"]))
    rev = len(c["shingles"] & r["shingles"]) / max(1, len(r["shingles"]))
    fid = sum(1 for h in c["funcs"] if h in set(r["funcs"])) / max(1, len(c["funcs"]))
    pc = len(c["pshingles"] & r["pshingles"]) / max(1, len(c["pshingles"])) if c["pshingles"] else 0.0
    rset = set(r["funcs"])
    new_lines = sum(n for h, n in c["func_lines"] if h not in rset)
    return {"code_containment": cont, "code_containment_rev": rev, "func_identical": fid,
            "prompt_contain": pc, "novelty": 1 - cont,
            "prompt_novelty": 1 - pc if c["pshingles"] else 1.0, "new_lines": new_lines}


def shared_beyond(c, s, parents):
    """What candidate c shares with sibling s that is NOT explained by the declared public parent(s):
    (share of c's functions identical to one of s's but in no parent, share of c's prompt 5-grams in s but in no parent)."""
    pf = set().union(*[set(p["funcs"]) for p in parents]) if parents else set()
    pp = set().union(*[p["pshingles"] for p in parents]) if parents else set()
    sf = set(s["funcs"])
    fshare = sum(1 for h in c["funcs"] if h in sf and h not in pf) / max(1, len(c["funcs"]))
    pshare = len((c["pshingles"] & s["pshingles"]) - pp) / max(1, len(c["pshingles"])) if c["pshingles"] else 0.0
    return fshare, pshare


def collect(paths):
    files = []
    for p in paths:
        p = Path(p)
        files += sorted(p.glob("*.py")) if p.is_dir() else [p]
    return files


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("candidate")
    ap.add_argument("--parent", action="append", default=[], help="declared fork parent(s)")
    ap.add_argument("--sibling", action="append", default=[], help="our other hotkey's agent(s)")
    ap.add_argument("--against", nargs="*", default=[], help="public references (files/dirs)")
    ap.add_argument("--independent", action="store_true", help="candidate must not resemble any public agent")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    cand = Path(a.candidate)
    cf = fingerprint(cand.read_text())
    size = cand.stat().st_size
    rows, fails, notes = [], [], []
    parents = {Path(p).resolve() for p in a.parent}
    siblings = {Path(p).resolve() for p in a.sibling}
    refs = {}
    for p in a.parent + a.sibling:
        refs[Path(p).resolve()] = Path(p)
    for f in collect(a.against):
        refs.setdefault(f.resolve(), f)
    fps = {}
    for rp, p in refs.items():
        if rp == cand.resolve():
            continue
        try:
            fps[rp] = fingerprint(p.read_text(errors="ignore"))
        except SyntaxError:
            continue
    parent_fps = [fps[rp] for rp in fps if rp in parents]
    parent_fid = max([compare(cf, pf)["func_identical"] for pf in parent_fps], default=0.0)
    if size > MAX_BYTES:
        fails.append({"ref": "(size)", "role": "limit", "verdict": f"FAIL: {size:,} B > {MAX_BYTES:,} B"})
    for rp, rf in fps.items():
        p = refs[rp]
        m = compare(cf, rf)
        role = ("parent" if rp in parents else "sibling" if rp in siblings else
                "reference" if p.name in {"reference.py", "environment_agent.py"} else "public")
        verdict = "ok"
        if role == "sibling":
            fshare, pshare = shared_beyond(cf, rf, parent_fps)
            m["shared_new_funcs"], m["shared_new_prompt"] = fshare, pshare
            if m["func_identical"] > SIB_FUNC or fshare > SIB_NEW_FUNC or pshare > SIB_NEW_PROMPT:
                verdict = "FAIL"
        elif role == "parent":
            if m["func_identical"] > PARENT_FUNC or m["prompt_contain"] > PARENT_PROMPT or m["new_lines"] < PARENT_NEW_LINES:
                verdict = "FAIL"
            elif m["func_identical"] > PARENT_FUNC_AIM:
                verdict = "ok (above the 0.50 aim)"
        elif role == "reference":
            verdict = "ok (public reference agent, not counted against us)"
        else:
            # other public agents: overlap explained by the shared lineage of the parent is tolerated
            lim = 0.35 if a.independent else max(0.50, parent_fid + 0.05)
            if m["func_identical"] > lim:
                verdict = "FAIL"
        rows.append({"ref": str(p), "role": role, "verdict": verdict, **{k: round(v, 3) for k, v in m.items()}})
        if verdict == "FAIL":
            fails.append(rows[-1])
    if not parent_fps and not a.independent:
        notes.append("no --parent given: the fork-vs-parent gate was NOT evaluated")
    rows.sort(key=lambda r: (-r["code_containment"]))
    if a.json:
        print(json.dumps({"candidate": str(cand), "reachable_funcs": cf["n_funcs"],
                          "shingles": len(cf["shingles"]), "prompt_shingles": len(cf["pshingles"]),
                          "rows": rows, "pass": not fails}, indent=1))
    else:
        print(f"candidate {cand}: {cf['n_funcs']} reachable functions, {len(cf['shingles'])} code shingles, "
              f"{len(cf['pshingles'])} prompt 5-grams")
        print(f"size {size:,} B (limit {MAX_BYTES:,}); reachable lines in functions {cf['reach_lines']:,}")
        print(f"{'ref':50} {'role':8} {'fn=':>5} {'prompt':>6} {'newLn':>6} {'sibFn':>5} {'sibPr':>5} {'cont*':>5}  verdict")
        for r in sorted(rows, key=lambda r: (r["role"] not in ("parent", "sibling"), -r["func_identical"]))[:25]:
            print(f"{r['ref'][-50:]:50} {r['role']:8} {r['func_identical']:5.2f} {r['prompt_contain']:6.2f} {r['new_lines']:6d} "
                  f"{r.get('shared_new_funcs', float('nan')):5.2f} {r.get('shared_new_prompt', float('nan')):5.2f} {r['code_containment']:5.2f}  {r['verdict']}")
        print("(cont* = shingle containment, informational only: unrelated agents already score 0.42-0.78)")
        for n in notes:
            print("NOTE:", n)
        print("\nSIMILARITY GATE:", "PASS" if not fails else f"FAIL ({len(fails)} item(s))")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
