#!/usr/bin/env python
"""research-1 (a), (b), (e), (g-noise): race-level statistics from data/sn15.duckdb.
Prints markdown tables and writes research/out/*.csv|md.   .venv/bin/python research/r1_races.py"""
from __future__ import annotations

import math
import sys
from datetime import timedelta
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


def md(df, floatfmt=4):
    return df.round(floatfmt).to_markdown(index=False)


def main():
    con = duck(read_only=True)
    races = con.execute("SELECT * FROM races WHERE status='RACE_COMPLETE' ORDER BY race_number").df()
    races["done"] = pd.to_datetime(races.race_completed_at)
    q = con.execute("SELECT * FROM race_qualifiers").df()
    w = con.execute("SELECT * FROM race_windows").df()
    var = con.execute("SELECT * FROM variance ORDER BY race_number").df()
    th = con.execute("SELECT * FROM top_history ORDER BY top_at").df()
    th["top_at"] = pd.to_datetime(th.top_at)
    res = {}

    # ------------------------------------------------------------ (a) per-race field statistics
    rows = []
    for _, r in races.iterrows():
        n = int(r.race_number)
        s = q[(q.race_number == n) & q.race_score.notna()].race_score.sort_values(ascending=False).to_numpy()
        k = math.ceil(len(s) / 2)
        anchor = s[:k].mean()
        keep = math.ceil(0.35 * len(s))
        cut = s[keep - 1] if len(s) else np.nan                     # last survivor's raw score
        elim = q[(q.race_number == n) & q.eliminated_at.notna()]
        elim = elim[pd.to_datetime(elim.eliminated_at).between(r.done - timedelta(seconds=30), r.done + timedelta(minutes=5))]
        v = var[var.race_number == n]
        rows.append({
            "race": n, "n_scored": len(s), "anchor": anchor, "best_raw": s[0], "median_raw": np.median(s),
            "top10_sd": s[:10].std(ddof=0), "top10_range": s[0] - s[9], "top30_sd": s[:30].std(ddof=0),
            "tophalf_sd": s[:k].std(ddof=0), "all_sd": s.std(ddof=0),
            "cut_raw_35pct": cut, "cut_delta": cut - anchor,
            "n_elim_obs": len(elim), "elim_share_obs": len(elim) / len(s) if len(s) else np.nan,
            "max_raw_among_elim": elim.race_score.max() if len(elim) else np.nan,
            "min_raw_among_survivors": np.nan,
            "val_median_spread": v.median_spread.iloc[0] if len(v) else np.nan,
            "val_mean_spread": v.mean_spread.iloc[0] if len(v) else np.nan,
            "n_pairs": v.n_pairs.iloc[0] if len(v) else np.nan})
    R = pd.DataFrame(rows)
    R.to_csv(OUT / "race_stats.csv", index=False)
    print("## per-race field statistics (races 36-48)\n")
    print(md(R[R.race >= 36][["race", "n_scored", "anchor", "best_raw", "top10_sd", "top30_sd", "tophalf_sd", "all_sd", "cut_raw_35pct", "cut_delta", "n_elim_obs", "elim_share_obs", "val_median_spread"]]))

    # ------------------------------------------------------------ (a) persistence: delta(n) vs delta(n-1) for same version
    d = w[(~w.is_seed) & (w.w_race_number == w.race_number)][["agent_version_id", "race_number", "raw_score", "delta", "anchor", "rank"]].drop_duplicates(["agent_version_id", "race_number"])
    pair_rows = []
    for n in range(35, 49):
        a = d[d.race_number == n].set_index("agent_version_id")
        b = d[d.race_number == n - 1].set_index("agent_version_id")
        j = a.join(b, lsuffix="_n", rsuffix="_p", how="inner")
        if len(j) < 10:
            continue
        slope = np.polyfit(j.delta_p, j.delta_n, 1)[0]
        top = j[j.delta_p >= j.delta_p.quantile(0.9)]
        pair_rows.append({"race_pair": f"{n - 1}->{n}", "n_common": len(j), "corr_delta": j.delta_n.corr(j.delta_p),
                          "spearman": j.delta_n.corr(j.delta_p, method="spearman"), "slope_delta": slope,
                          "sd_delta_prev": j.delta_p.std(), "sd_delta_now": j.delta_n.std(),
                          "top_decile_prev_mean_delta": top.delta_p.mean(), "same_agents_now_mean_delta": top.delta_n.mean(),
                          "sd_of_diff": (j.delta_n - j.delta_p).std()})
    PR = pd.DataFrame(pair_rows)
    PR.to_csv(OUT / "persistence.csv", index=False)
    print("\n## persistence of deltas between consecutive races (same version, both raced)\n")
    print(md(PR))

    # ------------------------------------------------------------ (b) champions
    first_race_n = 38
    t0 = races[races.race_number == first_race_n].done.iloc[0] - timedelta(minutes=1)
    ch = th[th.top_at >= t0].copy().reset_index(drop=True)
    rows = []
    for i, c in ch.iterrows():
        crown = races[races.done <= c.top_at + timedelta(seconds=5)].race_number.max()
        wc = w[(w.agent_version_id == c.agent_version_id) & (w.race_number == crown)].sort_values("w_race_number", ascending=False)
        qrow = q[(q.agent_version_id == c.agent_version_id) & (q.race_number == crown)]
        prev = th[th.top_at < c.top_at].iloc[-1]
        prev_q = q[(q.agent_version_id == prev.agent_version_id) & (q.race_number == crown)]
        days_prev = (c.top_at - prev.top_at).total_seconds() / 86400
        nxt = th[th.top_at > c.top_at]
        end = nxt.top_at.iloc[0] if len(nxt) else pd.Timestamp("2026-12-09T09:00:00")
        reign_days = (end - c.top_at).total_seconds() / 86400
        deltas = list(wc.delta.round(4))
        rows.append({"champion": f"{c.agent_name} v{c.version_number}", "crowned_after_race": int(crown),
                     "top_at": c.top_at, "pooled": qrow.weighted_score.iloc[0] if len(qrow) else np.nan,
                     "deltas_r0_r-1_r-2": str(deltas), "n_real_races": int((~wc.is_seed).sum()),
                     "is_v1": int(c.version_number == 1),
                     "prev_top": f"{prev.agent_name} v{prev.version_number}",
                     "prev_pooled_that_race": prev_q.weighted_score.iloc[0] if len(prev_q) else np.nan,
                     "margin_needed": 0.011 * 0.5 ** (days_prev / 3.5),
                     "gap_over_prev": (qrow.weighted_score.iloc[0] - prev_q.weighted_score.iloc[0]) if len(qrow) and len(prev_q) else np.nan,
                     "reign_days": reign_days, "ended": bool(len(nxt)),
                     "same_hotkey_as_prev": bool(c.miner_hotkey == prev.miner_hotkey)})
    C = pd.DataFrame(rows)
    C.to_csv(OUT / "champions.csv", index=False)
    print("\n## champions since race 38\n")
    print(md(C))
    # all 26 for the headline stats
    allc = th.copy()
    allc["next_top_at"] = allc.top_at.shift(-1)
    allc["reign_days"] = (allc.next_top_at - allc.top_at).dt.total_seconds() / 86400
    done = allc.dropna(subset=["reign_days"])
    first_raced_v1 = int((allc.version_number == 1).sum())
    print(f"\nall champions: {len(allc)}; distinct hotkeys {allc.miner_hotkey.nunique()}; distinct agent versions {allc.agent_version_id.nunique()}; "
          f"v1 winners {first_raced_v1}; mean completed reign {done.reign_days.mean():.2f} d (median {done.reign_days.median():.2f}, n={len(done)}); "
          f"first top {allc.top_at.min()}, last {allc.top_at.max()}")
    res["champs_all"] = dict(n=len(allc), v1=first_raced_v1, mean_reign=float(done.reign_days.mean()), median=float(done.reign_days.median()))

    # ------------------------------------------------------------ (b) what the incumbent did during its reign
    rows = []
    for _, c in ch.iterrows():
        mine = w[(w.agent_version_id == c.agent_version_id) & (w.w_race_number == w.race_number) & (~w.is_seed)].sort_values("race_number")
        for _, x in mine.iterrows():
            rows.append({"champion": f"{c.agent_name} v{c.version_number}", "race": int(x.race_number), "raw": x.raw_score,
                         "raw_rank_in_race": x["rank"], "delta": x.delta})
    pd.DataFrame(rows).to_csv(OUT / "champion_race_by_race.csv", index=False)
    print("\n## champions' own race-by-race deltas (all races they ran)\n")
    print(md(pd.DataFrame(rows)))

    # ------------------------------------------------------------ (e) survival
    print("\n## (e) survival: raw cut per race as delta, and top-10-pooled eliminated\n")
    rows = []
    for _, r in races.iterrows():
        n = int(r.race_number)
        qs = q[(q.race_number == n)].copy()
        qs["elim_here"] = pd.to_datetime(qs.eliminated_at).between(r.done - timedelta(seconds=30), r.done + timedelta(minutes=5))
        top10 = qs[qs.race_rank <= 10]
        rows.append({"race": n, "n": len(qs), "elim_here": int(qs.elim_here.sum()),
                     "top10_pooled_elim": int(top10.elim_here.sum()), "top10_n": len(top10),
                     "top10_pooled_min_raw_delta": (top10.race_score - R[R.race == n].anchor.iloc[0]).min() if len(top10) else np.nan})
    S = pd.DataFrame(rows).merge(R[["race", "cut_raw_35pct", "cut_delta", "anchor"]], on="race")
    S.to_csv(OUT / "survival.csv", index=False)
    print(md(S[S.race >= 36]))
    tail = S[S.race >= 36]
    print(f"\nraces 36-48: top-10-by-pooled agents eliminated in the same race: {int(tail.top10_pooled_elim.sum())} of {int(tail.top10_n.sum())} slots "
          f"({tail.top10_pooled_elim.sum() / tail.top10_n.sum():.1%}); all races: {int(S.top10_pooled_elim.sum())}/{int(S.top10_n.sum())}")

    # ------------------------------------------------------------ (g) same-version noise
    print("\n## (g) same-version race-to-race noise\n")
    d2 = d.sort_values(["agent_version_id", "race_number"])
    g = d2.groupby("agent_version_id")
    rows = []
    for av, x in g:
        if len(x) >= 3:
            rows.append({"avid": av, "n": len(x), "sd_delta": x.delta.std(ddof=1), "sd_raw": x.raw_score.std(ddof=1), "mean_delta": x.delta.mean()})
    N = pd.DataFrame(rows)
    # use only versions with consecutive races and compare early vs late era
    N.to_csv(OUT / "noise_versions.csv", index=False)
    print(f"versions with >=3 races: {len(N)}; pooled within-version SD of delta {math.sqrt((N.sd_delta ** 2 * (N.n - 1)).sum() / (N.n - 1).sum()):.4f} "
          f"(median per-version SD {N.sd_delta.median():.4f}); SD of raw {math.sqrt((N.sd_raw ** 2 * (N.n - 1)).sum() / (N.n - 1).sum()):.4f}")
    # difference between consecutive races, same version: SD(diff)/sqrt2 estimates per-race noise
    dd = []
    for av, x in d2.groupby("agent_version_id"):
        x = x.sort_values("race_number")
        for (a1, a2) in zip(x.itertuples(), list(x.itertuples())[1:]):
            if a2.race_number == a1.race_number + 1:
                dd.append((a2.race_number, a2.delta - a1.delta))
    DD = pd.DataFrame(dd, columns=["race", "diff"])
    for lo, hi, lab in ((1, 47, "races 2-47 (single-world era)"), (48, 48, "race 48 (new measurement)")):
        e = DD[(DD.race >= lo) & (DD.race <= hi)]
        if len(e) > 5:
            print(f"- {lab}: n={len(e)} consecutive-race pairs, SD(delta_n - delta_n-1) = {e['diff'].std():.4f} => per-race noise (if no skill drift) <= {e['diff'].std() / math.sqrt(2):.4f}")
    top = d2.merge(q[["race_number", "agent_version_id", "race_rank"]], on=["race_number", "agent_version_id"])
    DD2 = []
    for av, x in top.sort_values("race_number").groupby("agent_version_id"):
        xs = list(x.itertuples())
        for a1, a2 in zip(xs, xs[1:]):
            if a2.race_number == a1.race_number + 1 and a1.race_rank <= 30:
                DD2.append((a2.race_number, a2.delta - a1.delta))
    D2 = pd.DataFrame(DD2, columns=["race", "diff"])
    for lo, hi, lab in ((36, 47, "races 36-47"), (48, 48, "race 48")):
        e = D2[(D2.race >= lo) & (D2.race <= hi)]
        if len(e) > 5:
            print(f"- top-30 (by pooled rank in the earlier race) only, {lab}: n={len(e)}, SD(diff) = {e['diff'].std():.4f}, per-race <= {e['diff'].std() / math.sqrt(2):.4f}, mean diff {e['diff'].mean():+.4f} (regression to the mean)")
    D2.to_csv(OUT / "top30_consecutive_diffs.csv", index=False)
    print("\nvalidator variance by race (spread = top validator score - bottom, per agent):\n")
    print(md(R[R.race >= 36][["race", "n_pairs", "val_mean_spread", "val_median_spread"]]))
    vv = con.execute("SELECT race_number, validator_name, pairs_evaluated, mean_delta_vs_peers, std_dev FROM variance_validators WHERE race_number>=46 ORDER BY race_number, validator_name").df()
    print(md(vv))


if __name__ == "__main__":
    main()
