#!/usr/bin/env python
"""Pairwise similarity of the released agents in data/code (+ reference agent), using ops/similarity.py metrics.
ast.parse only; nothing is imported or run.  Usage: .venv/bin/python research/r2_similarity_matrix.py"""
import sys, glob, os
sys.path.insert(0, "ops")
import similarity as S
import duckdb
c = duckdb.connect("data/sn15.duckdb", read_only=True)
names = {vid: f"{nm} v{v}" for vid, nm, v in c.execute("select agent_version_id,agent_name,version_number from agents").fetchall()}
files = sorted(glob.glob("data/code/*.py")) + ["agents/baselines/reference.py"]
fp = {os.path.basename(f)[:-3]: S.fingerprint(open(f, encoding="utf-8").read()) for f in files}
keys = list(fp)
lab = {k: names.get(k, k)[:18] for k in keys}
for metric in ("code_containment", "func_identical", "prompt_contain"):
    print(f"\n{metric}: share of ROW's reachable material found in COL")
    print(" " * 21 + " ".join(f"{i:>5d}" for i in range(len(keys))))
    for i, a in enumerate(keys):
        row = ["  -  " if i == j else f"{S.compare(fp[a], fp[b])[metric]:5.2f}" for j, b in enumerate(keys)]
        print(f"{i:2d} {lab[a]:18s}" + " ".join(row))
