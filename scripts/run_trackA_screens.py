"""Release rule and proposal screens (docs/track_a_protocol.md, deviation 11). Exploratory, post hoc, no LLM calls.

    .venv/bin/python scripts/run_trackA_screens.py --panel masked

Reads the frozen LLM generations and outputs/trackA/<panel>/; writes only to outputs/trackA/<panel>_screens/.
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
SCREENS = {"none": (False, False), "S1": (True, False), "S2": (False, True), "S1+S2": (True, True)}
_G: dict = {}


def _work(key: str) -> dict:
    from inventory_llm import core, policy_backtest, trackA
    base = trackA.build_item(key, _G["grouped"][key], _G["valid_end"])
    alpha = min(max(base.stats["service_level"], 0.5), 0.999)
    fb = trackA.a4_tuned_ss(base, alpha)
    out: dict = {"key": key, "arms": [], "llm": []}
    for rule, multi in (("R1", False), ("R2", True)):
        it = replace(base, multi_lot=multi)
        if multi:                                   # (r,Q) arms re-tuned under (r,nQ); R1 and A4 come from the frozen file
            for arm in ARMS[:2]:
                for b in trackA.BETAS:
                    p = trackA.ARMS[arm](it, b)
                    r = trackA.replay_test(it, p["rop"], p["oq"], p["out_to"])
                    out["arms"].append({"item": key, "arm": arm, "beta": b, "rop": p["rop"], "oq": p["oq"], "fill": r["fill"], "cost": r["cost"]})
        for run in _G["runs"]:
            art = json.loads((ROOT / "outputs" / "runs" / run / "agentic_runs" / key / "output.json").read_text(encoding="utf-8"))
            pol = policy_backtest._llm_policy(art, it.stats)
            assert pol["out_to"] is None
            for screen, (s1, s2) in SCREENS.items():
                r_, q_, status = int(pol["rop"]), int(pol["oq"]), "accepted"
                if s1:
                    fixed = trackA.storage_screen(r_, q_, it.cap, it.moq)
                    if fixed is None:
                        status = "escalated"
                    elif fixed != (r_, q_):
                        (r_, q_), status = fixed, "repaired"
                if s2 and status != "escalated" and trackA.replay_window(it, r_, q_)["fill"] < alpha:
                    status = "flagged"
                if status in ("escalated", "flagged"):
                    res = trackA.replay_test(it, fb["rop"], fb["oq"], fb["out_to"])
                else:
                    res = trackA.replay_test(it, r_, q_)
                out["llm"].append({"item": key, "plant": it.plant, "run": run, "rule": rule, "screen": screen, "status": status,
                                   "fill": res["fill"], "cost": res["cost"], "demand": res["demand"],
                                   "over_days": res["days_over_cap"], "sub_moq": int(res["min_release"] < it.moq),
                                   "opens_within_cap": int(not it.cap or it.init_test <= it.cap)})
    return out


def _read(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _dump(path: Path, rows: list[dict]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--panel", choices=PANELS, required=True)
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    args = ap.parse_args()
    os.environ["INVENTOR_DATA_CSV"] = str(PANELS[args.panel]["csv"])
    from inventory_llm import core, trackA

    src = ROOT / "outputs" / "trackA" / args.panel
    out = ROOT / "outputs" / "trackA" / f"{args.panel}_screens"
    out.mkdir(parents=True, exist_ok=True)
    frozen_arms, frozen_llm = _read(src / "arms_swept.csv"), _read(src / "llm_items.csv")
    cohort = sorted({r["item"] for r in frozen_llm})
    runs = PANELS[args.panel]["runs"]
    grouped = core.load_grouped_rows()
    _G.update(grouped=grouped, valid_end=core.validation_end(grouped), runs=runs)
    with mp.get_context("fork").Pool(args.workers) as pool:
        res = pool.map(_work, cohort, chunksize=4)
    llm = [r for x in res for r in x["llm"]]
    nq_arms = [r for x in res for r in x["arms"]]
    _dump(out / "llm_screens.csv", llm)
    _dump(out / "arms_rnq.csv", nq_arms)

    # regression: unscreened one-lot replay must equal the frozen core.simulate replay
    frozen = {(r["item"], r["run"]): (float(r["fill"]), float(r["cost"])) for r in frozen_llm}
    # Fill must match exactly. Cost may differ where core.simulate delivers an end-of-window order across a gap in the
    # records (fallback due date current + 7 * lead days); fast_sim, used for all cells and benchmarks, does not.
    cost_diffs = []
    for r in llm:
        if r["rule"] == "R1" and r["screen"] == "none":
            f, c = frozen[(r["item"], r["run"])]
            assert abs(f - r["fill"]) < 1e-9, r
            if abs(c - r["cost"]) >= 1e-6:
                cost_diffs.append(r["cost"] - c)
    print(f"unscreened R1 vs frozen replay: fill identical; cost differs in {len(cost_diffs)} pair-runs, total {sum(cost_diffs):.1f}")

    idx = {k: i for i, k in enumerate(cohort)}
    betas = list(trackA.BETAS)
    plants = np.array([k.split("__", 1)[0] for k in cohort])
    curves = {}
    for rule in ("R1", "R2"):
        fill = {a: np.full((len(cohort), len(betas)), np.nan) for a in ARMS}
        cost = {a: np.full((len(cohort), len(betas)), np.nan) for a in ARMS}
        source = [r for r in frozen_arms if r["arm"] in (ARMS if rule == "R1" else ("A4_tuned_ss",))]
        for r in source + (nq_arms if rule == "R2" else []):
            i, j = idx[r["item"]], betas.index(float(r["beta"]))
            fill[r["arm"]][i, j], cost[r["arm"]][i, j] = float(r["fill"]), float(r["cost"])
        assert not any(np.isnan(fill[a]).any() for a in ARMS)
        curves[rule] = (fill, cost)

    demand = np.array([sum(float(r["demand"]) for r in llm if r["item"] == k and r["rule"] == "R1" and r["screen"] == "none") / len(runs) for k in cohort])
    masks = {"all": np.ones(len(cohort), bool), **{p: plants == p for p in sorted(set(plants))}}
    rep: dict = {"panel": args.panel, "status": "exploratory, post hoc, not blind (protocol deviation 11)", "n": len(cohort), "cells": {}, "benchmarks": {}}
    for rule, (fill, cost) in curves.items():
        rep["benchmarks"][rule] = {a: {"beta": betas, "mean_fill": fill[a].mean(0).tolist(), "mean_cost": cost[a].mean(0).tolist(),
                                       "volume_fill": ((fill[a] * demand[:, None]).sum(0) / demand.sum()).tolist()} for a in ARMS}
        for screen in SCREENS:
            rows = [r for r in llm if r["rule"] == rule and r["screen"] == screen]
            lf, lc = np.zeros(len(cohort)), np.zeros(len(cohort))
            for r in rows:
                lf[idx[r["item"]]] += r["fill"] / len(runs)
                lc[idx[r["item"]]] += r["cost"] / len(runs)
            kept = [r for r in rows if r["opens_within_cap"] and r["status"] in ("accepted", "repaired")]
            cell = {"shares": {s: sum(r["status"] == s for r in rows) / len(rows) for s in ("accepted", "repaired", "escalated", "flagged")},
                    "kept_pair_runs_opening_within_cap": len(kept),
                    "kept_with_over_cap_days": sum(r["over_days"] > 0 for r in kept),
                    "kept_with_sub_moq_release": sum(r["sub_moq"] for r in kept), "by_group": {}}
            for name, m in masks.items():
                g = {"mean_fill": float(lf[m].mean()), "volume_fill": float((lf[m] * demand[m]).sum() / demand[m].sum()), "mean_cost": float(lc[m].mean())}
                for a in ARMS:
                    g[a] = {k: trackA.matched_service(lf[m], lc[m], fill[a][m], cost[a][m], w, winsor=win)
                            for k, w, win in (("raw", None, None), ("capped99", None, 0.99), ("volume", demand[m], None))}
                cell["by_group"][name] = g
            rep["cells"][f"{rule}|{screen}"] = cell
    (out / "screens_report.json").write_text(json.dumps(rep, indent=2), encoding="utf-8")

    pct = lambda x: "n/a" if x != x else f"{100 * x:+.1f}%"
    for name, cell in rep["cells"].items():
        g = cell["by_group"]["all"]
        print(f"{name:10s} fill {100 * g['mean_fill']:.2f} vol {100 * g['volume_fill']:.1f} cost {g['mean_cost']:.0f} | rep {100 * cell['shares']['repaired']:.1f} esc {100 * cell['shares']['escalated']:.1f} flag {100 * cell['shares']['flagged']:.1f} "
              f"| kept {cell['kept_pair_runs_opening_within_cap']} overcap {cell['kept_with_over_cap_days']} subMOQ {cell['kept_with_sub_moq_release']} | "
              + "  ".join(f"vs {a[:2]} raw {pct(g[a]['raw']['rel_diff'])} cap {pct(g[a]['capped99']['rel_diff'])} [{g[a]['capped99']['ci95'][0]:.0f},{g[a]['capped99']['ci95'][1]:.0f}] vol {pct(g[a]['volume']['rel_diff'])}" for a in ARMS))
        for p in sorted(set(plants)):
            h = cell["by_group"][p]
            print(f"     {p:5s} fill {100 * h['mean_fill']:.2f} vol {100 * h['volume_fill']:.1f} cost {h['mean_cost']:.0f} | " + "  ".join(f"vs {a[:2]} {pct(h[a]['raw']['rel_diff'])}" for a in ARMS))
    for rule, d in rep["benchmarks"].items():
        j = betas.index(0.97)
        print(rule, "benchmarks at 0.97:", "  ".join(f"{a[:2]} fill {100 * v['mean_fill'][j]:.2f} vol {100 * v['volume_fill'][j]:.1f} cost {v['mean_cost'][j]:.0f}" for a, v in d.items()))


if __name__ == "__main__":
    main()
