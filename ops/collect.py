#!/usr/bin/env python
"""Incremental, resumable pull of public SN15 data into data/sn15.duckdb.

Layers
  data/raw_cache.sqlite  every API response, verbatim (immutable data is never re-fetched)
  data/sn15.duckdb       parsed tables, rebuilt from the raw layer by `--stages parse`
  data/code/             released agent source, downloaded as inert text (never executed here)

Stages (run in this order; each is resumable and obeys --max-requests / --max-minutes)
  meta      suites, top/payout/race snapshots, top history, leaderboards, validators, models
  races     every suite-160 race: detail (qualifiers + pooled windows) and validator-variance
  agents    status + runs list for the scope agents (top-N of each race from --first-race)
  runs      per-run task results (items) for scope (race, agent) pairs
  wide      per-task results of EVERY qualifier of --wide-races (1 request/agent: both validator runs)
  feedback  per-episode feedback (failure category, steps, tool calls, transcript), prioritised
  code      released code for champions since --first-race and the top 10 of races 46-48
  parse     rebuild DuckDB tables from the raw layer

Politeness: <= 1 request/s, Retry-After honoured (see oroapi.py). Public API only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from oroapi import (DATA, DB_PATH, Budget, Client, RawStore, duck, iso, utcnow)  # noqa: E402

SUITE = 160
CODE_DIR = DATA / "code"
ALL_STAGES = ["meta", "races", "agents", "runs", "wide", "feedback", "code", "parse"]
RECENT_H = 48           # a finished race is re-fetched until it is this old (embargo / late scores)


def ts(s):
    return datetime.fromisoformat(s) if s else None


class Out(Exception):
    """Raised when the request/time budget is exhausted."""


def check(c: Client):
    if c.budget.exhausted():
        raise Out()


# ------------------------------------------------------------------ meta
def stage_meta(c: Client):
    check(c)
    c.get("/v1/public/suites/current", refresh=True)
    c.get("/v1/public/suites", refresh=True)
    c.get("/v1/public/top", refresh=True, snapshot="top")
    c.get("/v1/public/top-miner-payout", refresh=True, snapshot="payout")
    c.get("/v1/public/races/current", refresh=True, snapshot="race_current")
    c.get("/v1/public/top/history", {"suite_id": SUITE}, refresh=True, snapshot="top_history")
    for st in ("qualifying", "race"):
        c.get("/v1/public/leaderboard", {"suite_id": SUITE, "score_type": st, "limit": 500,
                                         "offset": 0}, refresh=True, snapshot=f"leaderboard_{st}")
    c.get("/v1/public/validators", refresh=True, snapshot="validators")
    c.get("/v1/public/inference/models", {"provider": "openrouter"}, refresh=True,
          snapshot="models")
    c.get("/v1/public/inference/models", {"provider": "openrouter", "ranked": "true"},
          refresh=True, snapshot="models_ranked")
    c.get("/v1/public/trajectories/history", refresh=True, snapshot="trajectory_history")


# ------------------------------------------------------------------ races
def load_history(c: Client):
    races, off = [], 0
    while True:
        h = c.get("/v1/public/races/history", {"suite_id": SUITE, "limit": 100, "offset": off},
                  refresh=True)
        races += h["races"]
        off += 100
        if off >= h["total"]:
            break
    return sorted(races, key=lambda r: r["race_number"])


def race_max_age(r):
    done = ts(r.get("race_completed_at"))
    if r["status"] != "RACE_COMPLETE" or done is None:
        return 3 * 3600
    return 3 * 3600 if utcnow() - done < timedelta(hours=RECENT_H) else None


def stage_races(c: Client, races):
    for r in reversed(races):                       # newest first
        check(c)
        ma = race_max_age(r)
        c.get(f"/v1/public/races/{r['race_id']}", max_age_s=ma)
        check(c)
        c.get(f"/v1/public/races/{r['race_id']}/validator-variance", max_age_s=ma)


# ------------------------------------------------------------------ scope
def race_detail(c, r):
    return c.get(f"/v1/public/races/{r['race_id']}", max_age_s=race_max_age(r) or 10 ** 9)


def champions(c: Client):
    th = c.get("/v1/public/top/history", {"suite_id": SUITE}, max_age_s=10 ** 9)
    return sorted(th["entries"], key=lambda e: e["top_at"])


def champion_race(races, top_at):
    """Race after which this champion took the top (latest race completed at/before top_at)."""
    best = None
    t = ts(top_at)
    for r in races:
        d = ts(r.get("race_completed_at"))
        if d and d <= t + timedelta(seconds=5):
            best = r["race_number"]
    return best


def build_scope(c: Client, races, first_race, top_n):
    """{race_number: [{'avid','rank','reason'}]} for completed races >= first_race."""
    champs = champions(c)
    champ_at = {}
    for e in champs:
        champ_at.setdefault(champion_race(races, e["top_at"]), []).append(e["agent_version_id"])
    scope = {}
    for r in races:
        n = r["race_number"]
        if n < first_race or r["status"] != "RACE_COMPLETE":
            continue
        d = race_detail(c, r)
        if not d:
            continue
        qs = [q for q in d["qualifiers"]]
        qs.sort(key=lambda q: (q["race_rank"] if q["race_rank"] is not None else 10 ** 6,
                               -(q["race_score"] or 0)))
        rows, seen = [], set()
        for i, q in enumerate(qs[:top_n]):
            rows.append({"avid": q["agent_version_id"], "rank": i + 1, "reason": "top"})
            seen.add(q["agent_version_id"])
        by_raw = sorted([q for q in qs if q["race_score"] is not None], key=lambda q: -q["race_score"])
        for i, q in enumerate(by_raw[:10]):                      # top 10 by RAW score too (race_rank is by pooled)
            if q["agent_version_id"] not in seen:
                rows.append({"avid": q["agent_version_id"], "rank": 10 ** 3 + i, "reason": "top_raw"})
                seen.add(q["agent_version_id"])
        for i, q in enumerate(qs):
            extra = None
            if q["qualification_type"] == "INCUMBENT":
                extra = "incumbent"
            elif q["agent_version_id"] in champ_at.get(n, []):
                extra = "champion"
            if extra and q["agent_version_id"] not in seen:
                rows.append({"avid": q["agent_version_id"], "rank": i + 1, "reason": extra})
                seen.add(q["agent_version_id"])
        scope[n] = rows
    return scope


# ------------------------------------------------------------------ agents / runs
def stage_agents(c: Client, scope):
    done = set()
    for n in sorted(scope, reverse=True):
        for row in scope[n]:
            avid = row["avid"]
            if avid in done:
                continue
            done.add(avid)
            check(c)
            c.get(f"/v1/public/agent-versions/{avid}/status", max_age_s=24 * 3600)
            check(c)
            c.get(f"/v1/public/agent-versions/{avid}/runs", max_age_s=12 * 3600)


def agent_race_runs(c: Client, avid, n):
    runs = c.get(f"/v1/public/agent-versions/{avid}/runs", max_age_s=10 ** 9) or []
    out = [r for r in runs if r.get("phase") == "RACE" and r.get("race_number") == n
           and r.get("status") == "SUCCESS" and r.get("is_included", True)]
    return sorted(out, key=lambda r: r["completed_at"] or "")


def run_detail_ok(c: Client, eid):
    """cached detail that is final (released items)?"""
    c_ = c.store.get(f"GET /v1/public/evaluation-runs/{eid}")
    if not c_ or c_[0] != 200:
        return False
    d = json.loads(c_[1])
    it = d.get("items") or {}
    return bool(it.get("detail_released")) or d.get("status") != "SUCCESS"


def stage_runs(c: Client, scope):
    for n in sorted(scope, reverse=True):
        for row in scope[n]:
            for run in agent_race_runs(c, row["avid"], n):
                if run_detail_ok(c, run["eval_run_id"]):
                    continue
                check(c)
                c.get(f"/v1/public/evaluation-runs/{run['eval_run_id']}", refresh=True)


# ------------------------------------------------------------------ wide
def stage_wide(c: Client, races, wide_races):
    by_n = {r["race_number"]: r for r in races}
    for n in sorted(wide_races, reverse=True):
        r = by_n.get(n)
        if not r or r["status"] != "RACE_COMPLETE":
            continue
        d = race_detail(c, r)
        qs = sorted(d["qualifiers"], key=lambda q: (q["race_rank"] if q["race_rank"] is not None else 10 ** 6))
        print(f"  wide race {n}: {len(qs)} qualifiers", flush=True)
        for q in qs:
            check(c)
            c.get(f"/v1/public/agent-versions/{q['agent_version_id']}/problems",
                  {"race_id": r["race_id"]}, max_age_s=None)


# ------------------------------------------------------------------ feedback
def sample_rank(n, task_id):
    return hashlib.sha1(f"{n}:{task_id}".encode()).hexdigest()


def feedback_queue(c: Client, scope, tasks_per_agent, bucket, runs_per_agent):
    """Priority order: bucket (12-task slices of a per-race fixed task sample, so every race and
    agent gets the first slice before any gets the second), newest race, best rank."""
    q = []
    for n, rows in scope.items():
        for row in rows:
            runs = agent_race_runs(c, row["avid"], n)[:runs_per_agent]
            for run in runs:
                d = c.get(f"/v1/public/evaluation-runs/{run['eval_run_id']}", max_age_s=10 ** 9)
                if not d or not d.get("items"):
                    continue
                items = [i for i in d["items"]["items"] if i.get("episode_result_id")]
                items.sort(key=lambda i: sample_rank(n, i["item_id"]))
                for idx, it in enumerate(items[:tasks_per_agent]):
                    q.append((idx // bucket, -n, row["rank"], idx, it["episode_result_id"]))
    q.sort()
    return q


def stage_feedback(c: Client, scope, tasks_per_agent, bucket, runs_per_agent):
    q = feedback_queue(c, scope, tasks_per_agent, bucket, runs_per_agent)
    todo = [x for x in q if not c.is_cached(f"/v1/public/episode-results/{x[4]}/feedback",
                                            max_age_s=None)]
    print(f"  feedback queue: {len(q)} episodes, {len(q) - len(todo)} cached, {len(todo)} to fetch",
          flush=True)
    for k, x in enumerate(todo):
        check(c)
        c.get(f"/v1/public/episode-results/{x[4]}/feedback", max_age_s=12 * 3600)
        if k % 200 == 199:
            print(f"  feedback: {k + 1}/{len(todo)} fetched", flush=True)


# ------------------------------------------------------------------ code
def code_targets(c: Client, races, first_race):
    """Every champion since first_race (incl. the one reigning into it) + top 10 of races 46-48."""
    start = next((r for r in races if r["race_number"] == first_race - 1), None)
    t0 = ts(start["race_completed_at"]) if start and start.get("race_completed_at") else None
    out = {}
    for e in champions(c):
        if t0 is None or ts(e["top_at"]) >= t0 - timedelta(days=0):
            out[e["agent_version_id"]] = f"champion v{e['version_number']} {e['agent_name']}"
    for r in races:
        if 46 <= r["race_number"] <= 48 and r["status"] == "RACE_COMPLETE":
            d = race_detail(c, r)
            qs = sorted(d["qualifiers"], key=lambda q: (q["race_rank"] if q["race_rank"] is not None
                                                        else 10 ** 6))
            for q in qs[:10]:
                out.setdefault(q["agent_version_id"],
                               f"top10 race {r['race_number']} {q['agent_name']}")
    return out


def stage_code(c: Client, races, first_race):
    CODE_DIR.mkdir(parents=True, exist_ok=True)
    for avid, why in code_targets(c, races, first_race).items():
        dest = CODE_DIR / f"{avid}.py"
        key = f"CODE {avid}"
        prev = c.store.get(key)
        if dest.exists():
            continue
        check(c)
        st = c.get(f"/v1/public/agent-versions/{avid}/status", max_age_s=6 * 3600)
        avail = ts(st.get("code_available_at")) if st else None
        if avail and avail > utcnow():
            c.store.put(key, 403, json.dumps({"reason": "not released", "available_at": iso(avail),
                                              "why": why}))
            continue
        check(c)
        code, resp = c.post("/v1/public/artifacts/download-url",
                            {"artifact_type": "AGENT_CODE", "agent_version_id": avid})
        if code != 200:
            c.store.put(key, code, json.dumps({"reason": resp, "why": why}))
            print(f"  code {avid[:8]} {why}: HTTP {code} {str(resp)[:80]}", flush=True)
            continue
        n = c.download(resp["download_url"], dest)
        sha = hashlib.sha256(dest.read_bytes()).hexdigest()
        c.store.put(key, 200, json.dumps({"path": str(dest), "bytes": n, "sha256": sha,
                                          "why": why}))
        print(f"  code {avid[:8]} {why}: {n} bytes", flush=True)


# ------------------------------------------------------------------ parse
def stage_parse(store: RawStore):
    import pandas as pd

    def js(x):
        return None if x is None else json.dumps(x, separators=(",", ":"))

    races_rows, qual_rows, win_rows, var_rows, varv_rows = [], [], [], [], []
    agents_rows, runs_rows, item_rows, fb_rows, code_rows = [], [], [], [], []
    champ_rows, validators, wide_rows = [], [], []

    # races history
    hist = {}
    for key, status, body, _ in store.iter_prefix("GET /v1/public/races/history?"):
        if status == 200 and f"suite_id={SUITE}" in key:
            for r in json.loads(body)["races"]:
                hist[r["race_id"]] = r
    for r in hist.values():
        races_rows.append({k: r.get(k) for k in (
            "race_id", "race_number", "suite_id", "status", "qualifying_closes_at",
            "race_started_at", "race_completed_at", "winner_agent_version_id", "winner_score",
            "qualifying_threshold", "qualifier_count", "scored_count", "top50_mean", "top50_std",
            "created_at")})
    race_no = {r["race_id"]: r["race_number"] for r in hist.values()}

    for key, status, body, fetched in store.iter_prefix("GET /v1/public/races/"):
        if status != 200:
            continue
        rest = key[len("GET /v1/public/races/"):]
        if rest.startswith(("history", "current")):
            continue
        d = json.loads(body)
        if rest.endswith("/validator-variance"):
            rid = rest.split("/")[0]
            var_rows.append({"race_id": rid, "race_number": d.get("race_number"),
                             "n_pairs": d.get("n_pairs"), "mean_spread": d.get("mean_spread"),
                             "median_spread": d.get("median_spread"),
                             "max_spread": d.get("max_spread"),
                             "spread_buckets": js(d.get("spread_buckets")), "fetched_at": fetched})
            for v in d.get("validators", []):
                varv_rows.append({"race_id": rid, "race_number": d.get("race_number"), **v})
            continue
        if "/" in rest:
            continue
        race = d["race"]
        n = race["race_number"]
        if race["race_id"] not in hist:                      # e.g. the open race
            races_rows.append({k: race.get(k) for k in (
                "race_id", "race_number", "suite_id", "status", "qualifying_closes_at",
                "race_started_at", "race_completed_at", "winner_agent_version_id", "winner_score",
                "qualifying_threshold", "qualifier_count", "scored_count", "top50_mean",
                "top50_std", "created_at")})
        for q in d.get("qualifiers", []):
            qual_rows.append({"race_id": race["race_id"], "race_number": n,
                              **{k: q.get(k) for k in (
                                  "agent_version_id", "agent_name", "miner_hotkey",
                                  "version_number", "qualification_type", "qualifying_score",
                                  "race_score", "race_rank", "eliminated_at", "is_discarded",
                                  "weighted_score")}})
            for w in (q.get("window") or []):
                win_rows.append({"race_id": race["race_id"], "race_number": n,
                                 "agent_version_id": q["agent_version_id"],
                                 "w_race_id": w["race_id"], "w_race_number": w["race_number"],
                                 "raw_score": w["raw_score"], "rank": w["rank"],
                                 "anchor": w["anchor"], "delta": w["delta"],
                                 "is_seed": w["is_seed"]})

    for key, status, body, fetched in store.iter_prefix("GET /v1/public/agent-versions/"):
        if status != 200:
            continue
        rest = key[len("GET /v1/public/agent-versions/"):]
        avid, _, what = rest.partition("/")
        d = json.loads(body)
        if what == "status":
            agents_rows.append({"agent_version_id": avid, **{k: d.get(k) for k in (
                "agent_name", "miner_hotkey", "version_number", "suite_id", "submitted_at",
                "state", "eliminated_at", "eliminated_in_race_number", "final_score",
                "race_score", "weighted_score", "code_available_at", "release_state",
                "is_active_qualifier")}, "status_fetched_at": fetched})
        elif what.startswith("problems"):
            rid = what.split("race_id=")[-1] if "race_id=" in what else None
            for g in d.get("generated_results", []):
                ident, its = g["identity"], g["items"]
                for i in its.get("items", []):
                    wide_rows.append({"eval_run_id": ident["eval_run_id"], "agent_version_id": avid,
                                      "race_number": race_no.get(rid), "race_id": rid,
                                      "validator_hotkey": ident["validator_hotkey"], "task_id": i["item_id"],
                                      "family": i.get("family"), "status": i.get("status"),
                                      "verdict_status": i.get("verdict_status"), "paid_reward": i.get("paid_reward"),
                                      "step_count": i.get("step_count"), "episode_result_id": i.get("episode_result_id"),
                                      "run_score": ident.get("score")})
        elif what == "runs":
            for r in d:
                sm = r.get("sandbox_metadata") or {}
                scs = r.get("score_components_summary") or {}
                runs_rows.append({
                    "eval_run_id": r["eval_run_id"], "agent_version_id": avid,
                    "phase": r.get("phase"), "race_id": r.get("race_id"),
                    "race_number": r.get("race_number"), "validator_hotkey": r["validator_hotkey"],
                    "status": r["status"], "claimed_at": r["claimed_at"],
                    "completed_at": r.get("completed_at"), "score": r.get("validator_score"),
                    "is_included": r.get("is_included"),
                    "invalidation_reason": r.get("invalidation_reason"),
                    "failure_reason": r.get("failure_reason"),
                    "inference_total": r.get("inference_total"),
                    "inference_failure_count": r.get("inference_failure_count"),
                    "duration_seconds": sm.get("duration_seconds"),
                    "inference_cost_usd": sm.get("inference_cost_usd"),
                    "exit_code": sm.get("exit_code"), "task_count": scs.get("task_count"),
                    "runtime_version": (r.get("service_versions") or {}).get("runtime")})

    run_meta = {r["eval_run_id"]: r for r in runs_rows}
    for key, status, body, fetched in store.iter_prefix("GET /v1/public/evaluation-runs/"):
        if status != 200:
            continue
        d = json.loads(body)
        rm = run_meta.get(d["eval_run_id"], {})
        d.setdefault("race_number", rm.get("race_number"))
        d.setdefault("race_id", rm.get("race_id"))
        it = d.get("items") or {}
        for i in it.get("items", []):
            item_rows.append({"eval_run_id": d["eval_run_id"],
                              "agent_version_id": d["agent_version_id"],
                              "race_number": d.get("race_number"), "race_id": d.get("race_id"),
                              "validator_hotkey": d["validator_hotkey"],
                              "task_id": i["item_id"], "family": i.get("family"),
                              "status": i.get("status"), "verdict_status": i.get("verdict_status"),
                              "paid_reward": i.get("paid_reward"), "step_count": i.get("step_count"),
                              "episode_result_id": i.get("episode_result_id")})
    seen_items = {(r["eval_run_id"], r["task_id"]) for r in item_rows}
    for r in wide_rows:
        if (r["eval_run_id"], r["task_id"]) not in seen_items:
            item_rows.append({k: r[k] for k in ("eval_run_id", "agent_version_id", "race_number", "race_id", "validator_hotkey", "task_id", "family", "status", "verdict_status", "paid_reward", "step_count", "episode_result_id")})

    for key, status, body, fetched in store.iter_prefix("GET /v1/public/episode-results/"):
        if status != 200:
            continue
        d = json.loads(body)
        fb_rows.append({
            "episode_result_id": d["episode_result_id"], "task_id": d["task_id"],
            "family": d.get("family"), "phase": d.get("phase"), "outcome": d.get("outcome"),
            "passed": d.get("passed"), "paid_reward": d.get("paid_reward"),
            "step_count": d.get("step_count"), "tool_call_count": d.get("tool_call_count"),
            "search_call_count": d.get("search_call_count"),
            "termination_code": d.get("termination_code"),
            "failure_category": d.get("failure_category"), "end_reason": d.get("end_reason"),
            "n_issues": sum(x.get("count", 1) for x in d.get("observable_issues", [])),
            "issues": js(d.get("observable_issues")), "interaction": js(d.get("interaction"))})

    for key, status, body, _ in store.iter_prefix("CODE "):
        d = json.loads(body)
        code_rows.append({"agent_version_id": key.split()[1], "http_status": status,
                          "path": d.get("path"), "bytes": d.get("bytes"), "sha256": d.get("sha256"),
                          "why": d.get("why"), "note": None if status == 200 else json.dumps(d)})

    seen_tops = {}
    for cap, key, body in store.iter_snapshots("top_history"):
        for e in json.loads(body)["entries"]:
            seen_tops[e["agent_version_id"]] = e
    champ_rows = list(seen_tops.values())

    top_snap, payout_snap, race_cur, lb_rows = [], [], [], []
    for cap, key, body in store.iter_snapshots("top"):
        d = json.loads(body)
        top_snap.append({"captured_at": cap, **{k: d.get(k) for k in (
            "suite_id", "computed_at", "top_agent_version_id", "top_miner_hotkey", "top_score",
            "challenge_threshold", "margin")}, **{f"policy_{k}": v for k, v in
                                                   (d.get("policy") or {}).items()}})
    for cap, key, body in store.iter_snapshots("payout"):
        d = json.loads(body)
        payout_snap.append({"captured_at": cap, **d})
    for kind in ("leaderboard_qualifying", "leaderboard_race"):
        for cap, key, body in store.iter_snapshots(kind):
            d = json.loads(body)
            for e in d["entries"]:
                lb_rows.append({"captured_at": cap, "score_type": kind.split("_")[1],
                                "challenge_threshold": d.get("challenge_threshold"),
                                **{k: e.get(k) for k in (
                                    "rank", "agent_version_id", "agent_name", "miner_hotkey",
                                    "version_number", "final_score", "race_score", "eligible_at",
                                    "is_discarded", "is_miner_banned", "is_current_top", "was_top",
                                    "top_at", "is_active_qualifier", "eliminated_at",
                                    "weighted_score")}, "window": js(e.get("window"))})
    for cap, key, body in store.iter_snapshots("validators"):
        d = json.loads(body)
        for v in (d if isinstance(d, list) else d.get("validators", [])):
            validators.append({"captured_at": cap, **{k: (js(x) if isinstance(x, (dict, list)) else x)
                                                      for k, x in v.items()}})
    for cap, key, body in store.iter_snapshots("race_current"):
        d = json.loads(body)
        r = d.get("race")
        if r:
            for q in d.get("qualifiers", []):
                race_cur.append({"captured_at": cap, "race_number": r["race_number"],
                                 "race_id": r["race_id"], "status": r["status"],
                                 **{k: q.get(k) for k in (
                                     "agent_version_id", "agent_name", "miner_hotkey",
                                     "version_number", "qualification_type", "qualifying_score",
                                     "eliminated_at", "weighted_score")}})

    # attach race numbers to runs/items
    runs_df = pd.DataFrame(runs_rows).drop_duplicates("eval_run_id") if runs_rows else pd.DataFrame()
    tables = {
        "races": races_rows, "race_qualifiers": qual_rows, "race_windows": win_rows,
        "variance": var_rows, "variance_validators": varv_rows, "agents": agents_rows,
        "runs": runs_df.to_dict("records") if len(runs_df) else [], "run_items": item_rows,
        "episode_feedback": fb_rows, "code_artifacts": code_rows, "top_history": champ_rows,
        "top_snapshots": top_snap, "payout_snapshots": payout_snap,
        "leaderboard_snapshots": lb_rows, "validators": validators, "race_current": race_cur,
    }
    con = duck(DB_PATH)
    try:
        for name, rows in tables.items():
            con.execute(f"DROP TABLE IF EXISTS {name}")
            if rows:
                df = pd.DataFrame(rows)
                con.register("df_in", df)
                con.execute(f"CREATE TABLE {name} AS SELECT * FROM df_in")
                con.unregister("df_in")
        # the old v0 raw cache (from probing) lived in duckdb; drop it if still there
        con.execute("DROP TABLE IF EXISTS raw_responses")
        con.execute("CREATE OR REPLACE TABLE collect_meta AS SELECT now() AS parsed_at")
        counts = {n: (con.execute(f"SELECT count(*) FROM {n}").fetchone()[0] if rows else 0)
                  for n, rows in tables.items()}
    finally:
        con.close()
    print("  parsed:", ", ".join(f"{k}={v}" for k, v in counts.items()), flush=True)


# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--stages", default=",".join(ALL_STAGES),
                    help="comma list; default all (%(default)s)")
    ap.add_argument("--max-requests", type=int, default=0, help="stop after N API requests (0=no limit)")
    ap.add_argument("--max-minutes", type=float, default=0, help="stop after M minutes (0=no limit)")
    ap.add_argument("--first-race", type=int, default=40, help="deep-collect from this race number")
    ap.add_argument("--top-n", type=int, default=30, help="top N of each race are in scope")
    ap.add_argument("--wide-races", default="48", help="comma list of race numbers to cover for ALL qualifiers")
    ap.add_argument("--feedback-races", default="", help="restrict feedback to these races, e.g. 46,47,48 (default: scope)")
    ap.add_argument("--feedback-tasks", type=int, default=30,
                    help="episodes per (race, agent) to fetch feedback for (fixed per-race sample)")
    ap.add_argument("--feedback-bucket", type=int, default=12,
                    help="fetch feedback in slices of this many tasks per agent, all races first")
    ap.add_argument("--feedback-runs", type=int, default=1, help="validator runs per agent sampled")
    a = ap.parse_args()

    stages = [s.strip() for s in a.stages.split(",") if s.strip()]
    for s in stages:
        if s not in ALL_STAGES:
            sys.exit(f"unknown stage {s}")
    budget = Budget(a.max_requests, a.max_minutes)
    store = RawStore()
    c = Client(store, budget=budget)
    t0 = utcnow()
    print(f"[{iso(t0)}Z] collect start stages={stages}", flush=True)
    status = "complete"
    try:
        races = None
        if any(s in stages for s in ("races", "agents", "runs", "wide", "feedback", "code")):
            races = load_history(c)
        if "meta" in stages:
            print("stage meta", flush=True)
            stage_meta(c)
        if "races" in stages:
            print("stage races", flush=True)
            stage_races(c, races)
        scope = None
        if any(s in stages for s in ("agents", "runs", "feedback")):
            scope = build_scope(c, races, a.first_race, a.top_n)
            n_pairs = sum(len(v) for v in scope.values())
            print(f"  scope: {len(scope)} races, {n_pairs} (race, agent) pairs, "
                  f"{len({r['avid'] for v in scope.values() for r in v})} agent versions", flush=True)
        if "agents" in stages:
            print("stage agents", flush=True)
            stage_agents(c, scope)
        if "runs" in stages:
            print("stage runs", flush=True)
            stage_runs(c, scope)
        if "wide" in stages:
            print("stage wide", flush=True)
            stage_wide(c, races, [int(x) for x in a.wide_races.split(",") if x])
        if "feedback" in stages:
            print("stage feedback", flush=True)
            fscope = scope
            if a.feedback_races:
                keep = {int(x) for x in a.feedback_races.split(",")}
                fscope = {n: v for n, v in scope.items() if n in keep}
            stage_feedback(c, fscope, a.feedback_tasks, a.feedback_bucket, a.feedback_runs)
        if "code" in stages:
            print("stage code", flush=True)
            stage_code(c, races, a.first_race)
    except Out:
        status = "budget exhausted (resume by re-running)"
    finally:
        print(f"  requests={c.n_requests} cached_hits={c.n_cached} status={status}", flush=True)
        if "parse" in stages:
            print("stage parse", flush=True)
            stage_parse(store)
    print(f"[{iso(utcnow())}Z] done in {(utcnow() - t0).total_seconds():.0f}s", flush=True)


if __name__ == "__main__":
    main()
