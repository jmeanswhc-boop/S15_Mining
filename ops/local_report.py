#!/usr/bin/env python
"""Aggregate and compare local (Docker practice-world) runs.

  local_report.py summarize logs/local/<label>-<ts> [--label L]   mean / worst case / cost per task
  local_report.py compare BASE_DIR CAND_DIR [--repeat BASE_DIR2]   paired gate vs a baseline on the SAME seeds

Gate rule (see CLAUDE.md "submit gate"): on identical seeds, candidate mean AND candidate worst
case must beat the baseline by MORE than the run-to-run noise, where
  noise = max( SE of the paired per-seed differences,  SD of a repeated baseline run, if given )
A local score does not predict a race score (the practice world is compiled separately), so this
gate only screens for regressions and gross gains; it is necessary, never sufficient.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import statistics as st
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RACE_COST_FACTOR = 1.8   # race $/task over practice-world $/task for the same agent (ORO1: $0.055 / $0.030)


def parse_manifest(d: Path):
    seeds = {}
    for line in (d / "manifest.txt").read_text().splitlines():
        m = re.match(r"(\d+) rc=(\d+) rundir=(.*)", line)
        if m:
            seeds[int(m.group(1))] = (int(m.group(2)), m.group(3).strip())
    return seeds


def run_cost(rundir: Path):
    """Sum inference cost from any JSONL in the run dir carrying inference_cost_usd.
    Last entry per (problem_id, instance_id) wins (the file holds running totals)."""
    last = {}
    for f in rundir.rglob("*.jsonl"):
        try:
            for line in f.read_text(errors="ignore").splitlines():
                if "inference_cost_usd" not in line:
                    continue
                e = json.loads(line)
                if "inference_cost_usd" in e and "problem_id" in e:
                    last[(e["problem_id"], e.get("instance_id"))] = e
        except (OSError, json.JSONDecodeError):
            continue
    if not last:
        return None
    cost = sum(float(e.get("inference_cost_usd") or 0) for e in last.values())
    calls = sum(int(e.get("inference_total") or 0) for e in last.values())
    ptoks = sum(int(e.get("prompt_tokens") or 0) for e in last.values())
    ctoks = sum(int(e.get("completion_tokens") or 0) for e in last.values())
    per_problem = {}
    for (pid, _), e in last.items():
        per_problem[pid] = per_problem.get(pid, 0.0) + float(e.get("inference_cost_usd") or 0)
    return {"usd": cost, "calls": calls, "prompt_tokens": ptoks, "completion_tokens": ctoks,
            "per_problem": per_problem, "missing": sum(int(e.get("inference_cost_missing") or 0) for e in last.values())}


def load_seed(rundir: Path):
    s = json.loads((rundir / "summary.json").read_text())
    tasks = s["tasks"]
    return {"agg": s["aggregate_score"], "n": len(tasks),
            "scores": {t["task_id"]: t["score"] for t in tasks},
            "cats": [t["category"] or ("correct" if t["outcome"] == "completed" else t["outcome"]) for t in tasks],
            "status": s["status"], "cost": run_cost(rundir)}


def summarize(d: Path, label: str | None):
    seeds = parse_manifest(d)
    rows = {}
    for seed, (rc, rd) in sorted(seeds.items()):
        rd_p = Path(rd)
        if rc != 0 or not (rd_p / "summary.json").exists():
            print(f"seed {seed}: no result (rc={rc})")
            continue
        rows[seed] = load_seed(rd_p)
    if not rows:
        print("no completed seeds")
        return None
    aggs = [r["agg"] for r in rows.values()]
    n_tasks = sum(r["n"] for r in rows.values())
    cost_usd = sum(r["cost"]["usd"] for r in rows.values() if r["cost"])
    have_cost = all(r["cost"] for r in rows.values())
    cats = {}
    for r in rows.values():
        for c in r["cats"]:
            cats[c] = cats.get(c, 0) + 1
    out = {"label": label or d.name, "dir": str(d), "seeds": sorted(rows), "per_seed": {str(k): v["agg"] for k, v in rows.items()},
           "mean": st.mean(aggs), "worst": min(aggs), "best": max(aggs),
           "sd_seeds": st.pstdev(aggs) if len(aggs) > 1 else 0.0,
           "n_episodes": n_tasks, "categories": cats,
           "cost_usd_total": cost_usd if have_cost else None,
           "cost_per_task_usd": (cost_usd / n_tasks) if have_cost and n_tasks else None,
           "cost_per_task_worst_seed_usd": max((r["cost"]["usd"] / r["n"]) for r in rows.values()) if have_cost else None,
           "projected_race_run_usd_90_tasks": (cost_usd / n_tasks * 90) if have_cost and n_tasks else None}
    (d / "report.json").write_text(json.dumps(out, indent=1))
    print(f"\n=== {out['label']}: {len(rows)} seeds, {n_tasks} episodes ===")
    print("per-seed score :", "  ".join(f"{k}:{v:.3f}" for k, v in out["per_seed"].items()))
    print(f"mean {out['mean']:.4f}   worst-seed {out['worst']:.4f}   best {out['best']:.4f}   sd across seeds {out['sd_seeds']:.4f}")
    print("failure mix    :", {k: f"{v / n_tasks:.0%}" for k, v in sorted(cats.items(), key=lambda kv: -kv[1])})
    if have_cost:
        print(f"cost           : ${cost_usd:.3f} total, ${out['cost_per_task_usd']:.4f}/task "
              f"(worst seed ${out['cost_per_task_worst_seed_usd']:.4f}/task) => ~${out['projected_race_run_usd_90_tasks']:.2f} per 90-task race run")
        (ROOT / "logs" / "local").mkdir(parents=True, exist_ok=True)
        (ROOT / "logs" / "local" / "cost_per_task.json").write_text(json.dumps({"usd_per_task": out["cost_per_task_usd"], "from": out["label"]}))
    else:
        print("cost           : not found in run artifacts (inference_cost_usd) - do not rely on this run for the cost gate")
    return out


def compare(base_dir: Path, cand_dir: Path, repeat_dir: Path | None):
    b = json.loads((base_dir / "report.json").read_text())
    c = json.loads((cand_dir / "report.json").read_text())
    common = sorted(set(b["per_seed"]) & set(c["per_seed"]), key=int)
    if len(common) < 10:
        print(f"FAIL: only {len(common)} common seeds (need >= 10 identical seeds)")
        return False
    d = [c["per_seed"][s] - b["per_seed"][s] for s in common]
    se = st.stdev(d) / math.sqrt(len(d))
    rr = 0.0
    if repeat_dir:
        r2 = json.loads((repeat_dir / "report.json").read_text())
        rr = st.stdev([r2["per_seed"][s] - b["per_seed"][s] for s in common if s in r2["per_seed"]]) / math.sqrt(2)
    noise = max(se, rr)
    mean_gain = st.mean(d)
    worst_gain = min(c["per_seed"][s] for s in common) - min(b["per_seed"][s] for s in common)
    ok_mean, ok_worst = mean_gain > noise, worst_gain > noise
    print(f"seeds in common      : {len(common)}")
    print(f"paired mean gain     : {mean_gain:+.4f}   (cand {st.mean([c['per_seed'][s] for s in common]):.4f} vs base {st.mean([b['per_seed'][s] for s in common]):.4f})")
    print(f"worst-case gain      : {worst_gain:+.4f}   (cand {min(c['per_seed'][s] for s in common):.4f} vs base {min(b['per_seed'][s] for s in common):.4f})")
    print(f"noise (max of SE paired diff {se:.4f}, repeat-run SD {rr:.4f}) = {noise:.4f}")
    print(f"mean beats baseline by > noise : {'PASS' if ok_mean else 'FAIL'}")
    print(f"worst beats baseline by > noise: {'PASS' if ok_worst else 'FAIL'}")
    # Non-inferiority = gate 3b (user decision 2026-12-09, replacing "beat the baseline by more than noise"): on a practice world where the
    # parent already scores ~0.88 a candidate cannot show a gain larger than the noise, so the useful screen is "no regression".
    ni_mean = mean_gain >= -noise
    ni_worst = worst_gain >= -noise
    print(f"non-inferior (mean >= -noise)  : {'PASS' if ni_mean else 'FAIL'}   non-inferior worst seed: {'PASS' if ni_worst else 'FAIL'}   [GATE (b), user decision 2026-12-09]")
    if c.get("projected_race_run_usd_90_tasks") is not None:
        p = c["projected_race_run_usd_90_tasks"]
        pw = (c["cost_per_task_worst_seed_usd"] or 0) * 90
        # Local runs understate race spend: ORO1 costs $0.030/task here vs ~$0.055/task in races (research-1 (h)) => x1.8.
        F = RACE_COST_FACTOR
        print(f"projected race-run spend       : local ~${p:.2f} typical, ~${pw:.2f} worst seed; race-like x{F}: ~${p * F:.2f} typical, ~${pw * F:.2f} worst seed "
              f"(cap $4.50)  {'PASS' if pw * F <= 4.50 else 'FAIL'}")
    return ok_mean and ok_worst


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("summarize"); s.add_argument("dir"); s.add_argument("--label")
    c = sub.add_parser("compare"); c.add_argument("base"); c.add_argument("cand"); c.add_argument("--repeat")
    a = ap.parse_args()
    if a.cmd == "summarize":
        summarize(Path(a.dir), a.label)
    else:
        ok = compare(Path(a.base), Path(a.cand), Path(a.repeat) if a.repeat else None)
        sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
