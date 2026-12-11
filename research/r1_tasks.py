#!/usr/bin/env python
"""research-1 (a: worlds/tasks), (c) where top agents lose tasks, (d) cost. Needs run_items, runs, episode_feedback.
   .venv/bin/python research/r1_tasks.py [--feedback-only]"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "ops"))
from oroapi import duck  # noqa: E402

OUT = ROOT / "research" / "out"
OUT.mkdir(parents=True, exist_ok=True)
pd.set_option("display.width", 250)
pd.set_option("display.max_columns", 40)
pd.set_option("display.max_rows", 200)


def md(df, nd=4):
    return df.round(nd).to_markdown(index=False)


def main():
    con = duck(read_only=True)
    it = con.execute("SELECT * FROM run_items WHERE race_number IS NOT NULL").df()
    it["passed"] = (it.verdict_status == "passed").astype(int)
    runs = con.execute("SELECT * FROM runs WHERE phase='RACE'").df()
    qual = con.execute("SELECT race_number, agent_version_id, agent_name, race_score, race_rank, weighted_score FROM race_qualifiers").df()
    win = con.execute("SELECT race_number, agent_version_id, raw_score, rank AS raw_rank, anchor, delta FROM race_windows WHERE w_race_number=race_number").df()
    it = it.merge(win, on=["race_number", "agent_version_id"], how="left")
    it["top10"] = (it.raw_rank <= 10)
    print(f"run_items: {len(it)} rows, {it.eval_run_id.nunique()} runs, {it.agent_version_id.nunique()} agent versions, races {sorted(it.race_number.unique())}")

    # ------------------------------------------------------------ (a) worlds, tasks, validator runs per race
    g = it.groupby("race_number")
    A = pd.DataFrame({
        "agents": g.agent_version_id.nunique(), "runs": g.eval_run_id.nunique(),
        "tasks_per_run": g.apply(lambda x: x.groupby("eval_run_id").size().median()),
        "distinct_tasks": g.task_id.nunique(), "worlds(family)": g.family.nunique(),
        "runs_per_agent": g.apply(lambda x: x.groupby("agent_version_id").eval_run_id.nunique().mean()),
        "pass_rate": g.passed.mean()}).reset_index()
    A["tasks_x_runs_per_agent"] = A.tasks_per_run * A.runs_per_agent
    print("\n## (a) worlds / tasks / validator runs per race (agents with per-task data)\n")
    print(md(A))
    A.to_csv(OUT / "a_worlds.csv", index=False)
    fam = it.groupby(["race_number", "family"]).agg(tasks=("task_id", "nunique"), pass_rate=("passed", "mean")).reset_index()
    print(md(fam[fam.race_number >= 44]))

    # task difficulty distribution for the races with wide coverage
    print("\n## per-task pass rate across agents (task difficulty), races with >=25 agents (top 30 by raw score)\n")
    for n in sorted(it.race_number.unique()):
        x = it[it.race_number == n]
        if x.agent_version_id.nunique() < 25:
            continue
        tp = x.groupby("task_id").passed.mean()
        print(f"- race {n}: {len(tp)} tasks, agents {x.agent_version_id.nunique()}; share of tasks nobody passed {(tp == 0).mean():.1%}, "
              f"passed by <5% of agent-runs {(tp < 0.05).mean():.1%}, >=50% {(tp >= 0.5).mean():.1%}; "
              f"task pass-rate SD {tp.std():.3f}, mean {tp.mean():.3f}")

    # ------------------------------------------------------------ (c) pass rate by family, top10 vs field; steps on pass/fail
    print("\n## (c) top-10 (by raw race score) vs field, races 46-48\n")
    rows = []
    for n in (46, 47, 48):
        x = it[it.race_number == n]
        for fam_id, fx in list(x.groupby("family")) + [("ALL", x)]:
            t, f = fx[fx.top10], fx[~fx.top10]
            if len(t) and len(f):
                rows.append({"race": n, "family": fam_id, "top10_agents": t.agent_version_id.nunique(), "field_agents": f.agent_version_id.nunique(),
                             "top10_pass": t.passed.mean(), "field_pass": f.passed.mean(), "gap": t.passed.mean() - f.passed.mean(),
                             "top10_steps_pass": t[t.passed == 1].step_count.mean(), "top10_steps_fail": t[t.passed == 0].step_count.mean(),
                             "field_steps_pass": f[f.passed == 1].step_count.mean(), "field_steps_fail": f[f.passed == 0].step_count.mean()})
    C1 = pd.DataFrame(rows)
    print(md(C1))
    C1.to_csv(OUT / "c_family_top10_vs_field.csv", index=False)

    # steps: distribution on pass vs fail, all agents (post-48 regime) and the share of runs ending at the step cap
    for n in (47, 48):
        x = it[it.race_number == n]
        if x.empty:
            continue
        q = x.groupby("passed").step_count.describe()[["count", "mean", "25%", "50%", "75%", "max"]]
        print(f"\nrace {n}: steps by outcome\n{q.round(2).to_string()}")
        top_steps = x.step_count.quantile(0.99)
        print(f"race {n}: 99th percentile step_count {top_steps:.0f}; share of episodes at the max seen ({x.step_count.max():.0f}): {(x.step_count == x.step_count.max()).mean():.1%}")

    # ------------------------------------------------------------ (c) failure categories from feedback
    try:
        fb = con.execute("SELECT * FROM episode_feedback").df()
    except Exception:
        fb = pd.DataFrame()
    if len(fb):
        m = fb.merge(it[["episode_result_id", "race_number", "agent_version_id", "raw_rank", "top10", "eval_run_id"]], on="episode_result_id", how="left")
        print(f"\nepisode feedback rows: {len(m)} (races {sorted(m.race_number.dropna().unique().astype(int))}), agents {m.agent_version_id.nunique()}")
        m["failure_category"] = m.failure_category.fillna(pd.Series(np.where(m.passed, "passed", "none"), index=m.index))
        for n in sorted(m.race_number.dropna().unique()):
            x = m[m.race_number == n]
            tab = pd.crosstab(x.failure_category, x.top10.map({True: "top10", False: "field"}), normalize="columns")
            cnt = pd.crosstab(x.failure_category, x.top10.map({True: "top10", False: "field"}))
            print(f"\nrace {int(n)}: share of episodes by outcome/failure category (columns sum to 1); n=\n{cnt.sum().to_dict()}")
            print(tab.round(3).to_string())
        fails = m[m.passed == False]  # noqa: E712
        print("\nfailure categories among FAILED episodes only (top10 vs field), all fetched races:")
        t2 = pd.crosstab(fails.failure_category, fails.top10.map({True: "top10", False: "field"}), normalize="columns").round(3)
        print(t2.to_string())
        # steps / tool calls / search calls on pass vs fail
        agg = m.groupby(m.passed.map({True: "pass", False: "fail"})).agg(n=("episode_result_id", "count"), steps=("step_count", "mean"), tool_calls=("tool_call_count", "mean"),
                                                                       search_calls=("search_call_count", "mean"), issues=("n_issues", "mean"))
        print("\nsteps / tool calls / search calls by outcome\n" + agg.round(2).to_string())
        print("\ntermination codes\n" + pd.crosstab(m.termination_code, m.passed.map({True: "pass", False: "fail"})).to_string())
        print("\nend_reason on failed episodes\n" + fails.end_reason.value_counts(dropna=False).to_string())
        m.drop(columns=["interaction"]).to_csv(OUT / "c_feedback_joined.csv", index=False)

    # ------------------------------------------------------------ (d) cost
    print("\n## (d) cost: spend per race run vs score\n")
    runs = runs[runs.status == "SUCCESS"].copy()
    runs["cost"] = runs.inference_cost_usd
    runs["fail_rate"] = runs.inference_failure_count / runs.inference_total
    runs = runs.merge(win[["race_number", "agent_version_id", "raw_rank", "anchor"]], on=["race_number", "agent_version_id"], how="left")
    runs["score_vs_anchor"] = runs.score - runs.anchor
    print(f"race runs with cost data: {runs.cost.notna().sum()}")
    R = runs.groupby("race_number").agg(runs=("eval_run_id", "count"), cost_mean=("cost", "mean"), cost_p90=("cost", lambda s: s.quantile(.9)), cost_max=("cost", "max"),
                                         over_5=("cost", lambda s: (s > 5).mean()), over_4_5=("cost", lambda s: (s > 4.5).mean()),
                                         calls_mean=("inference_total", "mean"), call_fail_rate=("fail_rate", "mean"),
                                         dur_mean=("duration_seconds", "mean"), corr_cost_score=("cost", lambda s: s.corr(runs.loc[s.index, "score"]))).reset_index()
    print(md(R[R.race_number >= 40]))
    R.to_csv(OUT / "d_cost_by_race.csv", index=False)
    t10 = runs[(runs.raw_rank <= 10)]
    print("\ntop-10 (by raw) race runs: cost vs score\n")
    cols = ["race_number", "agent_version_id", "raw_rank", "score", "cost", "inference_total", "inference_failure_count", "duration_seconds"]
    nm = qual[["agent_version_id", "agent_name"]].drop_duplicates("agent_version_id")
    tt = t10.merge(nm, on="agent_version_id")[["race_number", "agent_name", "raw_rank", "score", "cost", "inference_total", "fail_rate", "duration_seconds"]]
    print(md(tt[tt.race_number >= 46].sort_values(["race_number", "raw_rank"])))
    # cap hits: cost >= 4.9 (cap is 5.0; calls in flight can overshoot)
    cap = runs[runs.cost >= 4.9]
    print(f"\nruns at/over the cap (cost >= $4.90): {len(cap)} of {runs.cost.notna().sum()} ({len(cap) / max(1, runs.cost.notna().sum()):.1%}); "
          f"mean score {cap.score.mean():.4f} vs {runs[runs.cost < 4.9].score.mean():.4f} for the rest; mean call-failure rate {cap.fail_rate.mean():.1%} vs {runs[runs.cost < 4.9].fail_rate.mean():.1%}")
    # paired: same agent, same race, two validators -> does the pricier (capped) run score lower?
    pv = runs.dropna(subset=["cost"]).groupby(["race_number", "agent_version_id"]).filter(lambda x: len(x) >= 2)
    prs = []
    for (n, av), x in pv.groupby(["race_number", "agent_version_id"]):
        x = x.sort_values("cost")
        prs.append({"race": n, "cost_lo": x.cost.iloc[0], "cost_hi": x.cost.iloc[-1], "score_lo_cost_run": x.score.iloc[0], "score_hi_cost_run": x.score.iloc[-1]})
    P = pd.DataFrame(prs)
    if len(P):
        P["dcost"] = P.cost_hi - P.cost_lo
        P["dscore"] = P.score_hi_cost_run - P.score_lo_cost_run
        for lo, hi in ((46, 47), (48, 48)):
            e = P[(P.race >= lo) & (P.race <= hi)]
            big = e[e.cost_hi >= 4.9]
            print(f"- races {lo}-{hi}: {len(e)} agent-races with 2 runs; costlier run scores {e.dscore.mean():+.4f} vs its cheaper twin (n={len(e)}); "
                  f"when the costlier run hit the cap (n={len(big)}): {big.dscore.mean():+.4f}")
    # cost vs rank buckets
    runs["rank_bucket"] = pd.cut(runs.raw_rank, [0, 10, 30, 90, 1000], labels=["1-10", "11-30", "31-90", "91+"])
    print("\ncost by raw-rank bucket (race 48)\n" + runs[runs.race_number == 48].groupby("rank_bucket", observed=True).agg(n=("cost", "count"), cost=("cost", "mean"), score=("score", "mean"), over_cap=("cost", lambda s: (s >= 4.9).mean())).round(3).to_string())
    runs.drop(columns=["failure_reason"], errors="ignore").to_csv(OUT / "d_runs.csv", index=False)


if __name__ == "__main__":
    main()
