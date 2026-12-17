"""A2 capped (s,S) arm (docs/track_a_protocol.md, deviation 10). Exploratory, post hoc, no LLM calls.

    .venv/bin/python scripts/run_trackA_capped.py --panel masked

Reads the frozen A3/A4 rows and LLM replays from outputs/trackA/<panel>/ and writes only to outputs/trackA/<panel>_a2/.
"""

from __future__ import annotations

import argparse
import csv
import json
import multiprocessing as mp
import os
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from run_trackA import PANELS  # noqa: E402

_G: dict = {}


def _work(key: str) -> list[dict]:
    from inventory_llm import trackA
    it = trackA.build_item(key, _G["grouped"][key], _G["valid_end"])
    out = []
    for b in trackA.BETAS:
        p = trackA.a2_capped_ss(it, b)
        r = trackA.replay_test_capped(it, p["rop"], p["out_to"], p["order_cap"])
        out.append({"item": key, "plant": it.plant, "arm": "A2_capped_ss", "beta": b, "rop": p["rop"], "out_to": p["out_to"],
                    "order_cap": p["order_cap"], "evals": p["evals"],
                    **{k: r[k] for k in ("fill", "cost", "orders", "capped_orders", "stockout_days", "demand", "days_over_cap")}})
    return out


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

    src = ROOT / "outputs" / "trackA" / args.panel
    out = ROOT / "outputs" / "trackA" / f"{args.panel}_a2"
    out.mkdir(parents=True, exist_ok=True)
    arms_rows, llm_rows = _read(src / "arms_swept.csv"), _read(src / "llm_items.csv")
    cohort = sorted({r["item"] for r in llm_rows})
    grouped = core.load_grouped_rows()
    _G["grouped"], _G["valid_end"] = grouped, core.validation_end(grouped)
    with mp.get_context("fork").Pool(args.workers) as pool:
        new = [r for chunk in pool.map(_work, cohort, chunksize=4) for r in chunk]
    with open(out / "a2_swept.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(new[0].keys()))
        w.writeheader()
        w.writerows(new)

    idx = {k: i for i, k in enumerate(cohort)}
    betas = list(trackA.BETAS)
    arms = ("A2_capped_ss", "A3_tuned_rq", "A4_tuned_ss")
    fill = {a: np.full((len(cohort), len(betas)), np.nan) for a in arms}
    cost = {a: np.full((len(cohort), len(betas)), np.nan) for a in arms}
    for r in arms_rows + new:
        if r["arm"] in arms:
            i, j = idx[r["item"]], betas.index(float(r["beta"]))
            fill[r["arm"]][i, j], cost[r["arm"]][i, j] = float(r["fill"]), float(r["cost"])
    assert not any(np.isnan(fill[a]).any() or np.isnan(cost[a]).any() for a in arms)
    runs = PANELS[args.panel]["runs"]
    lf, lc = np.zeros(len(cohort)), np.zeros(len(cohort))
    for r in llm_rows:
        lf[idx[r["item"]]] += float(r["fill"]) / len(runs)
        lc[idx[r["item"]]] += float(r["cost"]) / len(runs)
    plants = np.array([k.split("__", 1)[0] for k in cohort])

    def versus(mask: np.ndarray, a: str, b: str, winsor: float | None = None) -> dict:
        """Arm a minus arm b, both curves read at the LLM mean fill; paired bootstrap over pairs."""
        f = {x: fill[x][mask] for x in (a, b)}
        c = {x: cost[x][mask] for x in (a, b)}
        if winsor is not None:
            c = {x: np.minimum(v, np.quantile(v, winsor, axis=0)) for x, v in c.items()}
        ref = lf[mask]
        n = ref.size

        def stat(ix: np.ndarray) -> tuple[float, float]:
            x = float(ref[ix].mean())
            return tuple(trackA.interp_cost(f[k][ix].mean(0), c[k][ix].mean(0), x) for k in (a, b))

        ca, cb = stat(np.arange(n))
        rng = np.random.default_rng(trackA.BOOT_SEED)
        d = np.array([u - v for u, v in (stat(rng.integers(0, n, n)) for _ in range(trackA.BOOT_RESAMPLES))])
        d = d[~np.isnan(d)]
        return {"n": n, "ref_fill": float(ref.mean()), "cost_a": ca, "cost_b": cb, "rel_diff": ca / cb - 1.0,
                "ci95_rel_to_b": [float(np.quantile(d, q)) / cb for q in (0.025, 0.975)], "boot_valid_share": d.size / trackA.BOOT_RESAMPLES}

    every = np.ones(len(cohort), bool)
    masks = {"all": every, **{p: plants == p for p in sorted(set(plants))}}
    rep: dict = {"panel": args.panel, "status": "exploratory, post hoc (protocol deviation 10)", "a2_vs": {}, "llm_vs": {}}
    for name, m in masks.items():
        rep["a2_vs"][name] = {b: {"raw": versus(m, "A2_capped_ss", b), "capped99": versus(m, "A2_capped_ss", b, 0.99)}
                              for b in ("A4_tuned_ss", "A3_tuned_rq")}
        rep["llm_vs"][name] = {a: {k: trackA.matched_service(lf[m], lc[m], fill[a][m], cost[a][m], winsor=w)
                                   for k, w in (("raw", None), ("capped99", 0.99))} for a in arms}
    orders = sum(r["orders"] for r in new)
    rep["cap_use"] = {"clipped_share_of_test_orders": sum(r["capped_orders"] for r in new) / orders,
                      "share_item_targets_with_any_clipped": float(np.mean([r["capped_orders"] > 0 for r in new])),
                      "mean_evals": float(np.mean([r["evals"] for r in new]))}
    rep["curves"] = {a: {"mean_fill": fill[a].mean(0).tolist(), "mean_cost": cost[a].mean(0).tolist()} for a in arms}
    # volume-weighted fill of each arm at the targets that give the LLM's mean-of-pairs fill (descriptive)
    demand = np.array([float(next(r["demand"] for r in new if r["item"] == k)) for k in cohort])
    rep["wfill_at_ref"] = {
        name: {"LLM": float((lf[m] * demand[m]).sum() / demand[m].sum()),
               **{x: trackA.interp_cost(fill[x][m].mean(0), (fill[x][m] * demand[m, None]).sum(0) / demand[m].sum(), float(lf[m].mean()))
                  for x in arms}}
        for name, m in masks.items()}
    print("volume-weighted fill at reference:", json.dumps(rep["wfill_at_ref"]))
    (out / "a2_report.json").write_text(json.dumps(rep, indent=2), encoding="utf-8")

    print(f"n={len(cohort)} ref fill {100 * lf.mean():.2f}%  cap use {rep['cap_use']}")
    for name in masks:
        for b, d in rep["a2_vs"][name].items():
            print(f"  [{name}] A2 vs {b}: " + "  ".join(
                f"{k} {100 * v['rel_diff']:+.1f}% [{100 * v['ci95_rel_to_b'][0]:+.1f},{100 * v['ci95_rel_to_b'][1]:+.1f}] valid={v['boot_valid_share']:.2f}"
                for k, v in d.items()))
        for a, d in rep["llm_vs"][name].items():
            print(f"  [{name}] LLM vs {a}: " + "  ".join(
                f"{k} {100 * v['rel_diff']:+.1f}% diff {v['diff']:.0f} [{v['ci95'][0]:.0f},{v['ci95'][1]:.0f}]" for k, v in d.items()))


if __name__ == "__main__":
    main()
