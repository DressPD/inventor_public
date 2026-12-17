"""Whole-lot ordering rule R3 (docs/track_a_protocol.md, deviation 12). Exploratory, post hoc, no LLM calls.

    .venv/bin/python scripts/run_trackA_lots.py --panel masked

Reads the frozen LLM generations and outputs/trackA/<panel>/llm_items.csv; writes only to outputs/trackA/<panel>_lots/.
"""

from __future__ import annotations

import argparse
import csv
import json
import multiprocessing as mp
import os
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from run_trackA import PANELS  # noqa: E402

ARMS = ("A1_fill_rq", "A3_tuned_rq", "A4_tuned_ss")
FIXED = ("sap_derived", "slt_informed", "history_only", "empirical")
KEEP = ("fill", "cost", "orders", "demand", "days_over_cap", "ordered_units", "off_lot_releases", "n_days")
_G: dict = {}


def _work(key: str) -> list[dict]:
    from inventory_llm import core, policy_backtest, trackA
    base = trackA.build_item(key, _G["grouped"][key], _G["valid_end"])
    it = replace(base, lot=base.moq)
    stats = it.stats
    opens = int(not it.cap or it.init_test <= it.cap)
    rows = []

    def add(arm: str, beta: str, p: dict) -> None:
        r = trackA.replay_test(it, int(p["rop"]), int(p["oq"]), p.get("out_to"))
        rows.append({"item": key, "plant": it.plant, "arm": arm, "beta": beta, "rop": p["rop"], "oq": p["oq"],
                     "lot": it.moq, "cap": it.cap, "opens_within_cap": opens, **{k: r[k] for k in KEEP}})

    for run in _G["runs"]:
        art = json.loads((ROOT / "outputs" / "runs" / run / "agentic_runs" / key / "output.json").read_text(encoding="utf-8"))
        add("llm:" + run, "", policy_backtest._llm_policy(art, stats))
    fixed = (core.make_sap_policy(stats), core.make_rq_policy(stats), core.make_cold_rq_policy(stats),
             core.make_empirical_rq_policy(it.train_rows, stats))
    for name, pol in zip(FIXED, fixed):
        proj = core.project_policy_to_feasibility(pol, stats)
        if proj is not None:
            add(name, "", proj)
    for arm in ARMS:
        for b in trackA.BETAS:
            add(arm, str(b), trackA.ARMS[arm](it, b))
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--panel", choices=PANELS, required=True)
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    args = ap.parse_args()
    os.environ["INVENTOR_DATA_CSV"] = str(PANELS[args.panel]["csv"])
    from inventory_llm import core, trackA

    out = ROOT / "outputs" / "trackA" / f"{args.panel}_lots"
    out.mkdir(parents=True, exist_ok=True)
    with open(ROOT / "outputs" / "trackA" / args.panel / "llm_items.csv", encoding="utf-8") as fh:
        cohort = sorted({r["item"] for r in csv.DictReader(fh)})
    runs = PANELS[args.panel]["runs"]
    grouped = core.load_grouped_rows()
    _G.update(grouped=grouped, valid_end=core.validation_end(grouped), runs=runs)
    with mp.get_context("fork").Pool(args.workers) as pool:
        rows = [r for chunk in pool.map(_work, cohort, chunksize=4) for r in chunk]
    with open(out / "arms_lots.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    idx = {k: i for i, k in enumerate(cohort)}
    n, betas = len(cohort), list(trackA.BETAS)
    plants = np.array([k.split("__", 1)[0] for k in cohort])
    fill = {a: np.full((n, len(betas)), np.nan) for a in ARMS}
    cost = {a: np.full((n, len(betas)), np.nan) for a in ARMS}
    lf, lc, demand = np.zeros(n), np.zeros(n), np.zeros(n)
    fixed = {a: np.full((n, 3), np.nan) for a in FIXED}      # fill, cost, demand
    for r in rows:
        i = idx[r["item"]]
        if r["arm"] in ARMS:
            j = betas.index(float(r["beta"]))
            fill[r["arm"]][i, j], cost[r["arm"]][i, j] = r["fill"], r["cost"]
        elif r["arm"].startswith("llm:"):
            lf[i] += r["fill"] / len(runs)
            lc[i] += r["cost"] / len(runs)
            demand[i] = r["demand"]
        else:
            fixed[r["arm"]][i] = (r["fill"], r["cost"], r["demand"])
    assert not any(np.isnan(fill[a]).any() for a in ARMS)

    masks = {"all": np.ones(n, bool), **{p: plants == p for p in sorted(set(plants))}}
    rep: dict = {"panel": args.panel, "status": "exploratory, post hoc (protocol deviation 12)", "n": n, "groups": {}}
    for name, m in masks.items():
        g = {"llm": {"mean_fill": float(lf[m].mean()), "volume_fill": float((lf[m] * demand[m]).sum() / demand[m].sum()), "mean_cost": float(lc[m].mean())}}
        for a in ARMS:
            g[a] = {k: trackA.matched_service(lf[m], lc[m], fill[a][m], cost[a][m], w, winsor=win)
                    for k, w, win in (("raw", None, None), ("capped99", None, 0.99), ("volume", demand[m], None))}
        for a in FIXED:
            ok = m & ~np.isnan(fixed[a][:, 0])
            f, c, d = fixed[a][ok].T
            g[a] = {"n": int(ok.sum()), "mean_fill": float(f.mean()), "volume_fill": float((f * d).sum() / d.sum()),
                    "mean_cost": float(c.mean()), "llm_rel_cost": float(lc[ok].mean() / c.mean() - 1.0)}
        rep["groups"][name] = g
    j = betas.index(0.97)
    rep["benchmarks_at_097"] = {a: {"mean_fill": float(fill[a][:, j].mean()), "volume_fill": float((fill[a][:, j] * demand).sum() / demand.sum()),
                                    "mean_cost": float(cost[a][:, j].mean())} for a in ARMS}
    llm_rows = [r for r in rows if r["arm"].startswith("llm:")]
    rep["checks"] = {"off_lot_releases": sum(r["off_lot_releases"] for r in rows),
                     "over_cap_rows_opening_within_cap": sum(r["opens_within_cap"] and r["days_over_cap"] > 0 for r in rows),
                     "llm_share_r_plus_roundedQ_above_cap": float(np.mean([r["cap"] > 0 and r["rop"] + r["lot"] * -(-r["oq"] // r["lot"]) > r["cap"] for r in llm_rows]))}

    # simulated ordering against receipt history over the same test window (descriptive)
    hist_orders = hist_lots = hist_days = 0
    for k in cohort:
        it = trackA.build_item(k, grouped[k], _G["valid_end"])
        work = [r for r in it.test_rows if core.is_working_day(r)]
        rec = [core.f(r["goods_receipt_qty"], 0) for r in work]
        hist_days += len(work)
        hist_orders += sum(q > 0 for q in rec)
        hist_lots += sum(q / it.moq for q in rec if q > 0)
    orders = sum(r["orders"] for r in llm_rows)
    rep["practice"] = {"history": {"lots_per_receipt_day": hist_lots / hist_orders, "share_working_days_with_receipt": hist_orders / hist_days},
                       "llm_simulated": {"lots_per_order": sum(r["ordered_units"] / r["lot"] for r in llm_rows) / orders,
                                         "share_working_days_with_order": orders / sum(r["n_days"] for r in llm_rows)}}
    (out / "lots_report.json").write_text(json.dumps(rep, indent=2), encoding="utf-8")

    pct = lambda x: "n/a" if x != x else f"{100 * x:+.1f}%"
    for name, g in rep["groups"].items():
        l = g["llm"]
        print(f"[{name}] LLM fill {100 * l['mean_fill']:.2f} vol {100 * l['volume_fill']:.1f} cost {l['mean_cost']:.0f}")
        for a in ARMS:
            v = g[a]
            print(f"    vs {a:12s} raw {pct(v['raw']['rel_diff'])} [{v['raw']['ci95'][0]:.0f},{v['raw']['ci95'][1]:.0f}]  capped {pct(v['capped99']['rel_diff'])} [{v['capped99']['ci95'][0]:.0f},{v['capped99']['ci95'][1]:.0f}]  volume-matched {pct(v['volume']['rel_diff'])}")
        for a in FIXED:
            v = g[a]
            print(f"    vs {a:12s} (mean cost) {pct(v['llm_rel_cost'])}  arm cost {v['mean_cost']:.0f} fill {100 * v['mean_fill']:.1f} vol {100 * v['volume_fill']:.1f}")
    print("benchmarks at 0.97:", json.dumps({a: {k: round(x, 4) for k, x in v.items()} for a, v in rep["benchmarks_at_097"].items()}))
    print("checks:", rep["checks"])
    print("practice:", json.dumps(rep["practice"]))


if __name__ == "__main__":
    main()
