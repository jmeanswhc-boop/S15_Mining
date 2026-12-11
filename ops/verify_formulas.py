#!/usr/bin/env python
"""Verify, row by row, the scoring claims in the brief against data/sn15.duckdb.

 1. anchor     = mean of the top half (by raw race score) of a race's scored qualifiers
 2. delta      = raw_score - anchor
 3. pooled     = weighted_score = latest-race anchor + mean(last 3 deltas), missed races = delta 0
 4. margin     = 0.011 * 0.5 ** (days_as_top / 3.5);  challenge_threshold = top pooled + margin
 5. race-by-race replay: would "best challenger pooled >= incumbent pooled + margin" reproduce who
    actually took the top after each race?

Prints counts (exact at the API's 4-decimal precision / within 1e-4 / within 5e-4 / mismatch) and
writes docs/research/data-verification.md.   python ops/verify_formulas.py
"""
from __future__ import annotations

import math
import sys
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from oroapi import ROOT, duck  # noqa: E402

M0, HALF = 0.011, 3.5


def tiers(err: pd.Series):
    e = err.abs()
    return {"n": int(len(e)), "exact_4dp": int((e < 5e-5 + 1e-12).sum()),
            "within_1e-4": int((e <= 1e-4 + 1e-12).sum()), "within_5e-4": int((e <= 5e-4 + 1e-12).sum()),
            "mismatch": int((e > 5e-4 + 1e-12).sum()), "max_abs_err": float(e.max()) if len(e) else 0.0}


def main():
    con = duck(read_only=True)
    out = []
    P = out.append

    races = con.execute("SELECT * FROM races WHERE status='RACE_COMPLETE' ORDER BY race_number").df()
    q = con.execute("SELECT * FROM race_qualifiers").df()
    w = con.execute("SELECT * FROM race_windows").df()

    # ---- 1. anchor definition
    P("## 1. Anchor = mean of the top half of raw race scores")
    rows = []
    for _, r in races.iterrows():
        n = r.race_number
        scores = q[(q.race_number == n) & q.race_score.notna()].race_score.sort_values(ascending=False).to_numpy()
        # the anchor the API shows for race n (own window entry, any qualifier)
        a = w[(w.race_number == n) & (w.w_race_number == n)].anchor.dropna()
        api_anchor = a.iloc[0] if len(a) else np.nan
        k_floor, k_ceil = len(scores) // 2, math.ceil(len(scores) / 2)
        rows.append({"race": n, "api_anchor": api_anchor, "top50_mean_hist": r.top50_mean,
                     "recomp_floor": scores[:k_floor].mean() if k_floor else np.nan,
                     "recomp_ceil": scores[:k_ceil].mean() if k_ceil else np.nan,
                     "n_scored": len(scores), "distinct_anchor_values": a.nunique()})
    A = pd.DataFrame(rows)
    for col in ("top50_mean_hist", "recomp_floor", "recomp_ceil"):
        err = (A[col] - A.api_anchor).round(6)
        t = tiers(err.dropna())
        P(f"- `{col}` vs API anchor: exact@4dp {t['exact_4dp']}/{t['n']}, within 1e-4 {t['within_1e-4']}, "
          f"within 5e-4 {t['within_5e-4']}, mismatch {t['mismatch']} (max |err| {t['max_abs_err']:.5f})")
    P(f"- races whose own-window anchor takes more than one value across qualifiers: "
      f"{int((A.distinct_anchor_values > 1).sum())}")
    best = min(("top50_mean_hist", "recomp_floor", "recomp_ceil"), key=lambda c: (A[c] - A.api_anchor).abs().mean())
    P(f"- closest definition: **{best}**")
    mism = A[(A[best] - A.api_anchor).abs() > 5e-4]
    if len(mism):
        P("- anchor mismatches > 5e-4: " + ", ".join(f"race {int(x.race)} (api {x.api_anchor:.4f} vs {x[best]:.4f})" for _, x in mism.iterrows()))

    # ---- 2. delta
    P("\n## 2. delta = raw_score - anchor (every window row with a raw score)")
    ww = w[w.raw_score.notna()].copy()
    t = tiers((ww.raw_score - ww.anchor - ww.delta).round(6))
    P(f"- {t['n']} rows: exact@4dp {t['exact_4dp']}, within 1e-4 {t['within_1e-4']}, mismatch {t['mismatch']}")
    seeds = w[w.is_seed]
    P(f"- seed rows (races the version did not run): {len(seeds)}; all have delta 0: {bool((seeds.delta == 0).all())}")

    # ---- 3. pooled score
    P("\n## 3. pooled score = anchor(latest race) + mean(last 3 deltas); missed races count 0")
    rows = []
    for (rid, av), g in w.groupby(["race_id", "agent_version_id"]):
        g = g.sort_values("w_race_number", ascending=False)
        rn = g.race_number.iloc[0]
        own = g[g.w_race_number == rn]
        if own.empty:
            continue
        anchor = own.anchor.iloc[0]
        deltas = g.delta.to_numpy()[:3]
        k = len(deltas)
        rows.append({"race": rn, "avid": av, "n_window": k, "anchor": anchor,
                     "pred_mean3": anchor + deltas.sum() / 3.0,
                     "pred_meank": anchor + deltas.mean()})
    Pm = pd.DataFrame(rows).merge(q[["race_number", "agent_version_id", "weighted_score"]],
                                  left_on=["race", "avid"], right_on=["race_number", "agent_version_id"])
    Pm = Pm[Pm.weighted_score.notna()]
    for col in ("pred_mean3", "pred_meank"):
        t = tiers((Pm[col] - Pm.weighted_score).round(6))
        P(f"- `{col}` (divide by {'3 always' if col == 'pred_mean3' else 'window length'}) vs API weighted_score over "
          f"{t['n']} qualifier rows: exact@4dp {t['exact_4dp']} ({t['exact_4dp'] / t['n']:.1%}), within 1e-4 {t['within_1e-4']} "
          f"({t['within_1e-4'] / t['n']:.1%}), within 5e-4 {t['within_5e-4']}, mismatch {t['mismatch']} (max |err| {t['max_abs_err']:.5f})")
    P("- window length distribution: " + ", ".join(f"{k}: {v}" for k, v in Pm.n_window.value_counts().sort_index().items()))
    bad = Pm[(Pm.pred_mean3 - Pm.weighted_score).abs() > 5e-4]
    if len(bad):
        P("- mismatches by race: " + ", ".join(f"race {int(k)}: {v}" for k, v in bad.race.value_counts().sort_index().items()))
    # strongest test: rounding-free recompute using unrounded anchors where possible
    P("- note: the API rounds anchor, delta and weighted_score to 4 dp, so a recompute from the rounded columns can "
      "differ by up to ~1.5e-4 from the (separately rounded) published value; 'exact@4dp' counts rows reproduced to the printed digit.")

    # ---- 4. margin / threshold (snapshots)
    P("\n## 4. margin and challenge threshold (live snapshots of /top)")
    ts = con.execute("SELECT * FROM top_snapshots ORDER BY captured_at").df()
    for _, s in ts.iterrows():
        m = M0 * 0.5 ** (s.policy_days_as_top / HALF)
        P(f"- {s.captured_at}: margin API {s.margin:.6f} vs {m:.6f}; threshold API {s.challenge_threshold:.6f} vs "
          f"top_score+margin {s.top_score + m:.6f}; policy m0={s.policy_challenge_initial_margin}, half-life={s.policy_challenge_half_life_days} d")
    lb = con.execute("SELECT DISTINCT captured_at, challenge_threshold FROM leaderboard_snapshots").df()
    P(f"- leaderboard snapshots carry challenge_threshold values: {', '.join(f'{x:.6f}' for x in lb.challenge_threshold.unique()[:4])}")

    # ---- 5. replay of every race's top change
    P("\n## 5. Replay: does 'challenger pooled >= incumbent pooled + margin(days as top)' predict each top change?")
    th = con.execute("SELECT * FROM top_history ORDER BY top_at").df()
    th["top_at"] = pd.to_datetime(th.top_at)
    races["done"] = pd.to_datetime(races.race_completed_at)
    rows = []
    for i, r in races.iterrows():
        n = int(r.race_number)
        qs = q[q.race_number == n]
        new_top = th[(th.top_at >= r.done - timedelta(seconds=5)) & (th.top_at <= r.done + timedelta(minutes=10))]
        prev = th[th.top_at < r.done - timedelta(seconds=5)]
        days = (r.done - prev.top_at.iloc[-1]).total_seconds() / 86400 if len(prev) else np.nan
        margin = M0 * 0.5 ** (days / HALF) if days == days else np.nan
        # the incumbent is the reigning top going into the race (it may be listed SCORED, not INCUMBENT)
        inc = qs[qs.agent_version_id == prev.agent_version_id.iloc[-1]] if len(prev) else qs.iloc[0:0]
        inc_p = inc.weighted_score.iloc[0] if len(inc) and inc.weighted_score.notna().any() else np.nan
        ch = qs[(qs.agent_version_id != (prev.agent_version_id.iloc[-1] if len(prev) else "")) & qs.weighted_score.notna()
                & (~qs.is_discarded.fillna(False))]
        best = ch.sort_values("weighted_score", ascending=False).head(1)
        best_p = best.weighted_score.iloc[0] if len(best) else np.nan
        predicted = bool(best_p >= inc_p + margin) if (best_p == best_p and inc_p == inc_p and margin == margin) else None
        rows.append({"race": n, "incumbent_pooled": inc_p, "best_challenger_pooled": best_p, "days_as_top": days,
                     "margin": margin, "gap": best_p - inc_p if (best_p == best_p and inc_p == inc_p) else np.nan,
                     "best_listed_rank": float(best.race_rank.iloc[0]) if len(best) else np.nan,
                     "min_listed_rank": float(qs.race_rank.min()) if len(qs) else np.nan,
                     "predicted_change": predicted, "actual_change": len(new_top) > 0,
                     "new_top_is_best_challenger": bool(len(new_top) and len(best) and new_top.agent_version_id.iloc[0] == best.agent_version_id.iloc[0])})
    R = pd.DataFrame(rows)
    ok = R.dropna(subset=["predicted_change"])
    match = (ok.predicted_change == ok.actual_change)
    P(f"- races replayed: {len(ok)} (of {len(R)}; the rest lack an incumbent row or a prior top); "
      f"prediction matches actual outcome in **{int(match.sum())}/{len(ok)}**")
    P(f"- actual top changes: {int(R.actual_change.sum())}; of those, the new top was the best-pooled challenger in {int((R.actual_change & R.new_top_is_best_challenger).sum())}")
    chg = ok[ok.actual_change]
    P(f"- every actual change: new top was the public rank-1 AND cleared the margin: "
      f"{int((chg.best_listed_rank == 1).sum())}/{len(chg)} rank-1, {int((chg.gap >= chg.margin).sum())}/{len(chg)} cleared")
    fp = ok[ok.predicted_change & ~ok.actual_change]
    P(f"- false positives (cleared the margin, no change): {len(fp)}; in {int((fp.min_listed_rank > 1).sum())}/{len(fp)} of them "
      f"the race's rank-1 agent is absent from the public qualifier list (rank 1 hidden: banned/discarded/unlisted), "
      f"so the best LISTED challenger was not the real rank 1")
    for lo, hi in ((1, 20), (21, 40), (41, 48)):
        e = ok[(ok.race >= lo) & (ok.race <= hi)]
        if len(e):
            P(f"  - races {lo}-{hi}: {int((e.predicted_change == e.actual_change).sum())}/{len(e)} match")
    for _, x in ok[~match].iterrows():
        P(f"  - race {int(x.race)}: incumbent {x.incumbent_pooled:.4f}, best challenger {x.best_challenger_pooled:.4f}, "
          f"margin {x.margin:.4f} (days {x.days_as_top:.2f}) -> predicted {x.predicted_change}, actual {x.actual_change}")
    R.to_csv(ROOT / "data" / "replay_races.csv", index=False)

    text = "# Data verification (generated by ops/verify_formulas.py)\n\n" + "\n".join(out) + "\n"
    out = ROOT / "docs" / "research" / "data-verification.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text)
    print(text)


if __name__ == "__main__":
    main()
