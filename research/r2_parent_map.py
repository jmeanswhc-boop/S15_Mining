#!/usr/bin/env python
"""Structural map of a released parent agent (ast.parse only; never imports or runs it).
Usage: python research/r2_parent_map.py agents/baselines/oro1_v12.py
Reports: size, reachable share (same reachability as ops/similarity.py), lines per top-level def/class (reachable),
prompt-string volume, model names, cost/cap constants, tool-role vocabulary, decline sites."""
import ast, re, sys, collections
sys.path.insert(0, "ops")
import similarity as S

path = sys.argv[1]
src = open(path, encoding="utf-8").read()
lines = src.splitlines()
tree = ast.parse(src)
reach = S._reachable(tree)
rid = {id(n) for n in reach}

def span(n):
    return (n.end_lineno or n.lineno) - n.lineno + 1

top = [n for n in tree.body]
tot_lines = len(lines)
reach_lines = sum(span(n) for n in top if id(n) in rid)
print(f"file {path}: {len(src):,} bytes, {tot_lines:,} lines, top-level nodes {len(top)}, reachable top-level nodes {sum(1 for n in top if id(n) in rid)}")
print(f"reachable lines (top-level spans): {reach_lines:,} = {reach_lines/tot_lines:.1%} of file")

rows = []
for n in top:
    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        nm = n.name
        meths = [m for m in n.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))] if isinstance(n, ast.ClassDef) else []
        bases = [ast.unparse(b) for b in n.bases] if isinstance(n, ast.ClassDef) else []
        rows.append((span(n), "class" if isinstance(n, ast.ClassDef) else "def", nm, id(n) in rid, len(meths), bases))
rows.sort(reverse=True)
print("\nTop 35 top-level defs/classes by lines (R=reachable):")
for sp, kind, nm, r, nm_m, bases in rows[:35]:
    print(f"  {sp:6d} {kind:5s} {'R' if r else '-'} {nm}  methods={nm_m} bases={bases[:3]}")
cls = [r for r in rows if r[1] == "class"]
print(f"\nclasses: {len(cls)} ({sum(r[0] for r in cls):,} lines), reachable classes: {sum(1 for r in cls if r[3])} ({sum(r[0] for r in cls if r[3]):,} lines)")
fn = [r for r in rows if r[1] == "def"]
print(f"module functions: {len(fn)} ({sum(r[0] for r in fn):,} lines), reachable: {sum(1 for r in fn if r[3])} ({sum(r[0] for r in fn if r[3]):,} lines)")

# prompt-like strings
big = []
for n in ast.walk(tree):
    if isinstance(n, ast.Constant) and isinstance(n.value, str) and len(n.value.split()) >= 12:
        big.append(n.value)
print(f"\nprompt-like strings (>=12 words): {len(big)}, total {sum(len(b) for b in big):,} chars, largest {max((len(b) for b in big), default=0):,}")

# models, caps
mods = collections.Counter(re.findall(r"['\"]((?:anthropic|openai|google|deepseek|qwen|meta-llama|x-ai)/[a-z0-9.\-:]+)['\"]", src))
print("model strings:", dict(mods))
print("\ncap/cost-like module constants:")
for n in tree.body:
    if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
        nm = n.targets[0].id
        if re.search(r"(COST|BUDGET|CAP|USD|PRICE|MAX_|LIMIT|TIMEOUT|RETRY|STEP)", nm, re.I) and isinstance(n.value, (ast.Constant, ast.Dict, ast.UnaryOp)):
            v = ast.unparse(n.value)
            print(f"  L{n.lineno} {nm} = {v[:90]}")

# entry point
for n in tree.body:
    if isinstance(n, ast.FunctionDef) and n.name == "agent_main":
        print(f"\nagent_main at L{n.lineno}, {span(n)} lines")
        print("\n".join(lines[n.lineno-1:n.lineno+24]))
# decline-ish call sites
dec = [i+1 for i, l in enumerate(lines) if re.search(r"give_up|decline|cannot_find|no_match", l, re.I)]
print(f"\ndecline-related lines: {len(dec)}; first 12: {dec[:12]}")
