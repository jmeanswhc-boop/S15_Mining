#!/usr/bin/env python
"""research-1 (b): what changed between consecutive champions' released code, and which lineage is strongest.
Static analysis only (ast.parse / regex on text); downloaded agents are never imported or executed.
   .venv/bin/python research/r1_code.py"""
from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "ops"))
from oroapi import duck  # noqa: E402
from similarity import compare, fingerprint  # noqa: E402

OUT = ROOT / "research" / "out"
CODE = ROOT / "data" / "code"
pd.set_option("display.width", 250)
pd.set_option("display.max_columns", 40)


def md(df, nd=3):
    return df.round(nd).to_markdown(index=False)


def facts(src: str, allow: list[str]) -> dict:
    tree = ast.parse(src)
    funcs = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    strs = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    long_strs = [s for s in strs if len(s.split()) >= 12]
    models = sorted({m for m in allow if m.lower() in src.lower()})
    tools = sorted(set(re.findall(r'["\']([a-z_]{4,30})["\']\s*[:,]\s*\{?', src)) & {"find_products", "search_products", "view_product_information", "recommend_products", "terminate", "add_to_cart", "checkout"})
    return {"lines": src.count("\n") + 1, "bytes": len(src.encode()), "funcs": len(funcs), "prompt_words": sum(len(s.split()) for s in long_strs),
            "n_prompts": len(long_strs), "models": ",".join(models) or "-", "llm_calls": len(re.findall(r"chat/completions|\.completions\.create|inference", src)),
            "retries": len(re.findall(r"retry|retries|backoff|attempt", src, re.I)), "cost_guard": bool(re.search(r"cost|spend|budget|usd", src, re.I)),
            "temperature": ",".join(sorted(set(re.findall(r"temperature\W{1,4}([0-9.]+)", src)))) or "-"}


def main():
    con = duck(read_only=True)
    th = con.execute("SELECT * FROM top_history ORDER BY top_at").df()
    allow = list(json.load(open(ROOT / "data" / "allowlist_prices.json"))["allowlist"]["models"])
    allow += list(json.load(open(ROOT / "data" / "allowlist_prices.json"))["allowlist"]["aliases"])
    rows, fps = [], {}
    for _, r in th.iterrows():
        f = CODE / f"{r.agent_version_id}.py"
        row = {"champion#": len(rows) + 1, "name": r.agent_name, "v": r.version_number, "top_at": str(r.top_at)[:16], "final": r.final_score, "code": f.exists()}
        if f.exists():
            src = f.read_text(errors="replace")
            try:
                fps[r.agent_version_id] = fingerprint(src)
                row.update(facts(src, allow))
            except SyntaxError:
                row["code"] = "syntax?"
        rows.append(row)
    T = pd.DataFrame(rows)
    print("## (b) champions: released code facts\n")
    print(md(T))
    T.to_csv(OUT / "b_champion_code.csv", index=False)

    # consecutive similarity: how much of champion k's reachable code (AST 6-gram shapes) is already in champion k-1 / any earlier champion
    ids = [i for i in th.agent_version_id if i in fps]
    names = dict(zip(th.agent_version_id, th.agent_name + " v" + th.version_number.astype(str)))
    sims = []
    for k, i in enumerate(ids):
        prev = ids[k - 1] if k else None
        c = fps[i]
        prior = set().union(*(fps[j]["shingles"] for j in ids[:k])) if k else set()
        best = max(((j, compare(c, fps[j])) for j in ids[:k]), key=lambda t: t[1]["code_containment"], default=(None, None))
        sims.append({"champion": names[i], "vs_prev_contain": compare(c, fps[prev])["code_containment"] if prev else None,
                     "vs_prev_func_identical": compare(c, fps[prev])["func_identical"] if prev else None,
                     "vs_prev_prompt_contain": compare(c, fps[prev])["prompt_contain"] if prev else None,
                     "vs_any_earlier_contain": len(c["shingles"] & prior) / max(1, len(c["shingles"])) if k else None,
                     "closest": names[best[0]] if best[0] else None, "closest_contain": best[1]["code_containment"] if best[1] else None})
    S = pd.DataFrame(sims)
    print("\n## consecutive champions: share of this champion's reachable code already present in the previous / any earlier champion\n")
    print(md(S))
    S.to_csv(OUT / "b_champion_similarity.csv", index=False)
    print(f"\nmedian containment vs previous champion: {S.vs_prev_contain.median():.2f}; share of consecutive pairs above 0.5: {(S.vs_prev_contain > .5).mean():.0%}")


if __name__ == "__main__":
    main()
