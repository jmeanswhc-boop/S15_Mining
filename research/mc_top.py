#!/usr/bin/env python
"""Monte-Carlo of the SN15 top-slot dynamics (research-1 g / strategy delta requirement).

Model (calibrated to data in research/calibrate_mc.py):
  * every race ~N_NEW new versions enter; each has true skill s ~ N(0, TAU) (pass-rate points above a
    common level); survivors (top 35% by raw) and the incumbent race again next day
  * raw_t = level + s + eps, eps ~ N(0, SIGMA)  (SIGMA ~ binomial noise of ~180 episodes + run noise)
  * anchor_t = mean of the top ceil(n/2) raw scores; delta = raw - anchor; window = last 3 deltas (missing = 0)
  * a challenger takes the top at race t iff best non-incumbent M >= M_incumbent + margin(days_as_top),
    M = mean of last 3 deltas, margin = 0.011 * 0.5**(days/3.5), 1 race/day  (anchor cancels in the comparison)
  * our agent enters at race T0 with true expected delta DELTA (expected raw - expected anchor)
"""
from __future__ import annotations

import math
import numpy as np


def simulate(n_races=14, n_new=120, tau=0.01, sigma=0.0265, level=0.12, our_delta=None, burn=10,
             seed=0, keep=0.35, n_start=60, track=False):
    """One run. Returns dict with top-change flags and, if our_delta is not None, race index (1-based, relative
    to our entry) at which we took the top (None if never) and whether we were eliminated."""
    rng = np.random.default_rng(seed)
    # state arrays for active versions
    skill = list(rng.normal(0, tau, n_start))
    win = [[] for _ in range(n_start)]           # last deltas
    nr = [0] * n_start                           # races run so far
    log = []
    is_us = [False] * n_start
    top_idx = None
    top_since = 0                                # race index when crowned
    top_changes = 0
    champs = []
    us_taken = None
    us_alive = True
    # expected anchor offset (top-half mean of field) estimated ad hoc: E[top-half mean] - level
    first_done = False
    total = burn + n_races
    for t in range(total):
        # entrants
        new_s = list(rng.normal(0, tau, n_new))
        skill += new_s
        win += [[] for _ in new_s]
        nr += [0] * n_new
        is_us += [False] * n_new
        if our_delta is not None and t == burn:
            skill.append(None)                   # placeholder; set after anchor estimate
            win.append([])
            nr.append(0)
            is_us.append(True)
            us_i = len(skill) - 1
        n = len(skill)
        s_arr = np.array([x if x is not None else 0.0 for x in skill])
        raw = level + s_arr + rng.normal(0, sigma, n)
        if our_delta is not None and t >= burn and is_us and us_alive:
            # our true level relative to expected anchor: expected anchor ~ level + a_off (computed below)
            pass
        # expected anchor offset for our true delta: use a fresh no-us field draw expectation (approx via this race's
        # anchor excluding us): calibrate each race
        order = np.argsort(-raw)
        k = math.ceil(n / 2)
        anchor = raw[order[:k]].mean()
        if our_delta is not None and t >= burn and us_alive:
            exp_anchor = anchor  # realised anchor of this race (cancels noise in the anchor itself)
            idx = [i for i, u in enumerate(is_us) if u][0]
            true_raw = exp_anchor + our_delta
            raw[idx] = true_raw + rng.normal(0, sigma)
            order = np.argsort(-raw)
            anchor = raw[order[:k]].mean()
        delta = raw - anchor
        prev = np.array([w[-1] if w else np.nan for w in win])
        kk = np.array(nr)
        for i in range(n):
            win[i] = (win[i] + [delta[i]])[-3:]
            nr[i] += 1
        M = np.array([sum(w) / 3.0 for w in win])
        # top decision
        if top_idx is not None and top_idx < n:
            days = t - top_since
            margin = 0.011 * 0.5 ** (days / 3.5)
            best = max((i for i in range(n) if i != top_idx), key=lambda i: M[i])
            if M[best] >= M[top_idx] + margin:
                top_idx = best
                top_since = t
                if t >= burn:
                    top_changes += 1
                if is_us[best] and us_taken is None and t >= burn:
                    us_taken = t - burn + 1
                champs.append(M[best])
        elif top_idx is None:
            top_idx = int(np.argmax(M)); top_since = t
        # elimination: bottom 65% by raw (incumbent and winner exempt)
        keep_n = math.ceil(keep * n)
        surv = set(order[:keep_n].tolist())
        if t >= burn and track:
            top10 = np.argsort(-M)[:10]
            log.append({'sd_raw': float(raw.std()), 'k1_mean': float(delta[kk == 0].mean()), 'k2_mean': float(delta[kk == 1].mean()) if (kk == 1).any() else np.nan,
                        'persist': float(np.corrcoef(delta[~np.isnan(prev)], prev[~np.isnan(prev)])[0, 1]) if (~np.isnan(prev)).sum() > 10 else np.nan,
                        'top10_elim': float(np.mean([i not in surv for i in top10])), 'n': n, 'cut_delta': float(delta[order[keep_n - 1]])})
        surv.add(top_idx)
        surv.add(int(order[0]))
        new_idx = {}
        skill2, win2, us2, nr2 = [], [], [], []
        for i in range(n):
            if i in surv:
                new_idx[i] = len(skill2)
                skill2.append(skill[i]); win2.append(win[i]); us2.append(is_us[i]); nr2.append(nr[i])
            elif is_us[i]:
                us_alive = False
        top_idx = new_idx[top_idx]
        skill, win, is_us, nr = skill2, win2, us2, nr2
        if our_delta is not None and t >= burn and us_alive is False:
            pass
    return {"top_changes": top_changes, "races": n_races, "us_taken": us_taken, "us_alive": us_alive,
            "champ_M": champs, "log": log}


def p_top(our_delta, horizon=3, n_runs=400, **kw):
    hits = 0
    alive3 = 0
    for r in range(n_runs):
        out = simulate(n_races=max(horizon, 5), our_delta=our_delta, seed=1000 + r, **kw)
        if out["us_taken"] is not None and out["us_taken"] <= horizon:
            hits += 1
    return hits / n_runs


if __name__ == "__main__":
    import sys
    for d in (0.0, 0.01, 0.02, 0.03, 0.05):
        print(d, p_top(d, n_runs=100))
