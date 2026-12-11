#!/usr/bin/env python
"""Reveal analysis (corrects the regex classes in r3_conversation.py): a shopper reply 'reveals' a preference when it shares a content
word (5-letter stem) with the agent's question, i.e. it names the property asked about. Non-reveals are confusion or no-preference replies
(the persona vocabulary is too wide for regexes).  Sources: released race feedback (races 47-48 sample) and our local practice-world runs.
Usage: .venv/bin/python research/r3b_reveal.py"""
import duckdb, json, re, glob
import pandas as pd
pd.set_option("display.width", 200)
STOP = set("what would like which should have with that this your you for the and any are does need want about only each from into then when also they them there their will been were just more most some such than very".split())
tok = lambda s: {w[:5] for w in re.findall(r"[a-z]{4,}", s.lower()) if w not in STOP}
reveal = lambda q, a: int(len(tok(q) & tok(a)) >= 1)

c = duckdb.connect("data/sn15.duckdb", read_only=True)
rows = c.execute("""select r.race_number, f.family, f.task_id, f.passed, r.agent_version_id, f.termination_code, f.interaction
                    from run_items r join episode_feedback f using(episode_result_id)""").fetchall()
ep = []
for rn, fam, t, p, a, term, inter in rows:
    nq = nr = 0
    for e in json.loads(inter):
        s, q = e.get("shopper_message"), e.get("message")
        if s in (None, "null") or not s or not q: continue
        nq += 1; nr += reveal(q, s)
    ep.append((rn, fam, t, a, bool(p), term, nq, nr))
d = pd.DataFrame(ep, columns=["race", "world", "task", "agent", "passed", "term", "nq", "nrev"])
print("== race feedback sample: reveal share of replies and pass rate by number of reveals the episode obtained")
print(d.groupby("world").apply(lambda x: pd.Series({"episodes": len(x), "reveal_share": x.nrev.sum() / max(1, x.nq.sum()), "msgs/ep": x.nq.mean()})).round(2))
print(d.assign(rev=d.nrev.clip(upper=2)).groupby(["world", "rev"]).passed.agg(["size", "mean"]).round(2))
print("\n== per task (race 48 + 47): agents, passes, reveals per episode")
print(d.groupby(["world", "task"]).agg(n=("passed", "size"), passed=("passed", "sum"), reveals_per_ep=("nrev", "mean"), declines=("term", lambda s: (s == "declined").sum())).round(2))
print("\n== declines in the race sample:", int((d.term == "declined").sum()), "passed:", int(((d.term == "declined") & d.passed).sum()))

# local practice world (ORO1 baseline, 10 seeds x 10 problems)
import re as _re
man = open("logs/local/oro1v12-20261209T112126Z/manifest.txt").read().splitlines()
rec = []
def evs(o):
    if isinstance(o, list) and o and isinstance(o[0], dict) and "kind" in o[0]: return o
    if isinstance(o, dict):
        for v in o.values():
            r = evs(v)
            if r: return r
for l in man:
    m = _re.search(r"rundir=(.*)", l)
    if not m: continue
    rd = m.group(1).strip(); s = json.load(open(rd + "/summary.json")); sc = {t["task_id"]: t["score"] for t in s["tasks"]}
    blob = json.loads(_re.search(r'<script[^>]*type="application/json"[^>]*>(.*?)</script>', open(rd + "/trajectories.html", encoding="utf-8", errors="ignore").read(), _re.S).group(1))
    for e in blob["episodes"]:
        e = e["value"]["episode"]; q = None; nq = nr = 0
        for ev in evs(e["ledger"]) or evs(e) or []:
            if ev.get("kind") == "message": q = ev.get("text")
            elif ev.get("kind") == "reply" and q is not None: nq += 1; nr += reveal(q, ev["text"]); q = None
        tools = [x.get("tool") for x in e.get("call_trace", [])]
        rec.append((e["task_id"], sc.get(e["task_id"]), nq, nr, "give_up_task" in tools))
p = pd.DataFrame(rec, columns=["task", "score", "nq", "nrev", "declined"])
print("\n== local practice world, ORO1 v12 baseline (100 episodes)")
print(f"messages/episode {p.nq.mean():.2f}; reveal share of replies {p.nrev.sum() / p.nq.sum():.2f}; pass with 0 reveals {p[p.nrev == 0].score.mean():.2f} (n={int((p.nrev == 0).sum())}), with >=1 reveal {p[p.nrev >= 1].score.mean():.2f} (n={int((p.nrev >= 1).sum())})")
print(f"declines: {int(p.declined.sum())}, correct {int((p[p.declined].score == 1).sum())}  <- the practice world HAS correct-decline tasks; the race sample has none (0/138)")
