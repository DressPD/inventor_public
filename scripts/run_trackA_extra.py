"""Extra benchmark arms (deviation 13): TSB, bootstrap and MOQ-aware order-up-to, matched to the frozen LLM runs. No LLM calls.

    .venv/bin/python scripts/run_trackA_extra.py --panel masked

Reads outputs/trackA/<panel>/{llm_items,arms_swept}.csv and outputs/trackA/<panel>_lots/arms_lots.csv; writes outputs/trackA/<panel>_extra/.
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

REF = ("A1_fill_rq", "A3_tuned_rq", "A4_tuned_ss")
NEW = ("B1_tsb_rq", "B2_bootstrap_rq", "B3_moq_base_stock")
KEEP = ("fill", "cost", "orders", "demand", "days_over_cap", "min_release")
_G: dict = {}


def _work(key: str) -> list[dict]:
    from inventory_llm import trackA, trackA_extra
    base = trackA.build_item(key, _G["grouped"][key], _G["valid_end"])
    rows = []
    for rule in ("onelot", "lots"):
        it = replace(base, lot=base.moq) if rule == "lots" else base
        for arm, fn in trackA_extra.EXTRA_ARMS.items():
            for b in trackA.BETAS:
                p = fn(it, b)
                r = trackA.replay_test(it, int(p["rop"]), int(p["oq"]), p.get("out_to"))
                rows.append({"item": key, "rule": rule, "arm": arm, "beta": b, "rop": p["rop"], "oq": p["oq"],
                             "out_to": p.get("out_to"), **{k: r[k] for k in KEEP}})
    return rows


def _read(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--panel", choices=PANELS, required=True)
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    args = ap.parse_args()
    os.environ["INVENTOR_DATA_CSV"] = str(PANELS[args.panel]["csv"])
    from inventory_llm import core, trackA

    base = ROOT / "outputs" / "trackA"
    out = base / f"{args.panel}_extra"
    out.mkdir(parents=True, exist_ok=True)
    llm1 = _read(base / args.panel / "llm_items.csv")
    cohort = sorted({r["item"] for r in llm1})
    runs = PANELS[args.panel]["runs"]
    grouped = core.load_grouped_rows()
    _G.update(grouped=grouped, valid_end=core.validation_end(grouped))
    with mp.get_context("fork").Pool(args.workers) as pool:
        new_rows = [r for chunk in pool.map(_work, cohort, chunksize=4) for r in chunk]
    with open(out / "arms_extra.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(new_rows[0].keys()))
        w.writeheader()
        w.writerows(new_rows)

    idx = {k: i for i, k in enumerate(cohort)}
    n, betas = len(cohort), list(trackA.BETAS)
    plants = np.array([k.split("__", 1)[0] for k in cohort])
    arrays: dict = {}
    def put(rule: str, arm: str, item: str, beta: float, fill: float, cost: float) -> None:
        f, c = arrays.setdefault((rule, arm), (np.full((n, len(betas)), np.nan), np.full((n, len(betas)), np.nan)))
        f[idx[item], betas.index(beta)] = fill
        c[idx[item], betas.index(beta)] = cost
    for r in new_rows:
        put(r["rule"], r["arm"], r["item"], r["beta"], r["fill"], r["cost"])
    for r in _read(base / args.panel / "arms_swept.csv"):
        if r["arm"] in REF and r["item"] in idx:
            put("onelot", r["arm"], r["item"], float(r["beta"]), float(r["fill"]), float(r["cost"]))
    lots = _read(base / f"{args.panel}_lots" / "arms_lots.csv")
    for r in lots:
        if r["arm"] in REF and r["item"] in idx:
            put("lots", r["arm"], r["item"], float(r["beta"]), float(r["fill"]), float(r["cost"]))

    llm = {"onelot": {}, "lots": {}}
    demand = np.zeros(n)
    for r in llm1:
        d = llm["onelot"].setdefault(r["run"], (np.zeros(n), np.zeros(n)))
        d[0][idx[r["item"]]] = float(r["fill"])
        d[1][idx[r["item"]]] = float(r["cost"])
        demand[idx[r["item"]]] = float(r["demand"])
    for r in lots:
        if r["arm"].startswith("llm:"):
            d = llm["lots"].setdefault(r["arm"][4:], (np.zeros(n), np.zeros(n)))
            d[0][idx[r["item"]]] = float(r["fill"])
            d[1][idx[r["item"]]] = float(r["cost"])
    masks = {"all": np.ones(n, bool), **{p: plants == p for p in sorted(set(plants))}}

    rep: dict = {"panel": args.panel, "status": "exploratory (protocol deviation 13)", "n": n, "rules": {}}
    for rule in ("onelot", "lots"):
        lf = np.mean([llm[rule][r][0] for r in runs], axis=0)
        lc = np.mean([llm[rule][r][1] for r in runs], axis=0)
        g_rule: dict = {}
        for name, m in masks.items():
            g: dict = {"llm": {"mean_fill": float(lf[m].mean()), "mean_cost": float(lc[m].mean())}}
            for arm in REF + NEW:
                f, c = arrays[(rule, arm)]
                assert not np.isnan(f[m]).any(), (rule, arm)
                g[arm] = {k: trackA.matched_service(lf[m], lc[m], f[m], c[m], w, winsor=win)
                          for k, w, win in (("raw", None, None), ("capped99", None, 0.99))}
                j = betas.index(0.97)
                g[arm]["at_0.97"] = {"mean_fill": float(f[m][:, j].mean()), "mean_cost": float(c[m][:, j].mean())}
            g_rule[name] = g
        rep["rules"][rule] = g_rule
    rep["checks"] = {"min_release_below_moq_rows": int(sum(r["min_release"] < 1 for r in new_rows if r["min_release"] != float("inf")))}
    (out / "extra_report.json").write_text(json.dumps(rep, indent=2), encoding="utf-8")

    pct = lambda x: "n/a" if x != x else f"{100 * x:+.1f}%"
    for rule, g_rule in rep["rules"].items():
        for name, g in g_rule.items():
            print(f"[{rule}/{name}] LLM fill {100 * g['llm']['mean_fill']:.2f} cost {g['llm']['mean_cost']:.0f}")
            for arm in REF + NEW:
                v = g[arm]
                print(f"    vs {arm:18s} raw {pct(v['raw']['rel_diff'])} [{v['raw']['ci95'][0]:.0f},{v['raw']['ci95'][1]:.0f}] capped {pct(v['capped99']['rel_diff'])}  arm@0.97 fill {100 * v['at_0.97']['mean_fill']:.1f} cost {v['at_0.97']['mean_cost']:.0f}")


if __name__ == "__main__":
    main()
