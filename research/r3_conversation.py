#!/usr/bin/env python
"""Shopper-conversation mechanics in released race feedback (races 47-48 sample: 12 fixed tasks/race x 30 agents).
Reply classes are regex heuristics (REVEAL is 'anything else', so it over-counts). Usage: .venv/bin/python research/r3_conversation.py"""
import duckdb, json, re, collections
import pandas as pd
pd.set_option("display.width", 220); pd.set_option("display.max_columns", 30)
c = duckdb.connect("data/sn15.duckdb", read_only=True)
rows = c.execute("""select r.race_number rn, f.family fam, f.task_id t, f.passed p, f.termination_code term, f.failure_category cat,
                    r.agent_version_id a, f.interaction from run_items r join episode_feedback f using(episode_result_id)""").fetchall()
MULTI = re.compile(r"one thing at a|single query|space them out|each query|ask only one|one at a time|one question|one point|one query|separately|one by one|wait for my reply", re.I)
UNCL = re.compile(r"too dense|break it down|once more|cannot follow|not clear|could not decode|simpler|restate|repeat|send it again|say that again|didn't catch|come again|unclear|garbled|lost me|run that by me|turned around|flew past", re.I)
NOPREF = re.compile(r"don't mind|not picky|whichever|indifferent|open ground|surprise me|any of them|not attached|haven't got a lean|happy to take|skip|open road|not particular|anything on offer|up to you|your call|no strong|flexible|doesn't matter|choose whatever", re.I)
cls = lambda s: "MULTI" if MULTI.search(s) else "UNCLEAR" if UNCL.search(s) else "NOPREF" if NOPREF.search(s) else "REVEAL"
norm = lambda q: re.sub(r"[^a-z ]", "", (q or "").lower()).strip()

def qa(inter):
    return [(e.get("message"), e["shopper_message"]) for e in json.loads(inter)
            if e.get("shopper_message") not in (None, "null") and e.get("shopper_message")]

recs, after, nxt = [], collections.Counter(), collections.Counter()
for rn, fam, t, p, term, cat, a, inter in rows:
    pairs = qa(inter)
    for i, (q, s) in enumerate(pairs):
        recs.append((rn, fam, t, p, a, cls(s), len(re.findall(r",| or | and ", q or "")) + 1))
        if cls(s) in ("UNCLEAR", "MULTI"):
            if i + 1 < len(pairs):
                q2, s2 = pairs[i + 1]
                w1, w2 = set(norm(q).split()), set(norm(q2).split())
                same = len(w1 & w2) / max(1, len(w1 | w2)) >= 0.6
                after[(cls(s), "re-asked same property" if same else "moved on")] += 1
            else:
                after[(cls(s), "no further question")] += 1
d = pd.DataFrame(recs, columns=["rn", "fam", "t", "p", "a", "cls", "nprop"])
print("== (1) shopper reply classes by world (share of replies)")
print(d.groupby("fam").cls.value_counts(normalize=True).unstack(fill_value=0).round(2))
print("\n== (2) pass rate of episodes by whether the shopper ever sent a confusion-type reply")
ep = d.groupby(["rn", "fam", "t", "a"]).agg(conf=("cls", lambda s: int(s.isin(["MULTI", "UNCLEAR"]).any())), passed=("p", "first"))
print(ep.groupby(["fam", "conf"]).passed.agg(["size", "mean"]).round(2))
print("\n== (3) what the agent did after a confusion reply")
for k, v in sorted(after.items()): print("  ", k, v)
print("\n== (4) reply class by number of properties in the question, race 48")
x = d[d.rn == 48]; print(pd.crosstab(x.nprop.clip(upper=4), x.cls))
print("\n== (5) race-48 tasks: agents, passes, declines, failure mix")
df = pd.DataFrame([(fam, t, p, term, cat) for rn, fam, t, p, term, cat, a, i in rows if rn == 48], columns=["fam", "t", "p", "term", "cat"])
g = df.groupby(["fam", "t"]).agg(n=("p", "size"), passed=("p", "sum"), declined=("term", lambda s: (s == "declined").sum()),
                                 top_fail=("cat", lambda s: s.value_counts().index[0] if s.notna().any() else "-"))
print(g)
