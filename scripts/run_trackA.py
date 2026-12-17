"""Track A runner: classical baselines at swept service targets and matched-service comparison with frozen LLM runs.

    .venv/bin/python scripts/run_trackA.py --panel masked
    .venv/bin/python scripts/run_trackA.py --panel masked

No LLM calls. Reads the frozen generations in outputs/runs/, writes only to outputs/trackA/<panel>/.
Protocol: docs/track_a_protocol.md. Status of everything produced here: exploratory (origin 1 was already seen).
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

PANELS = {
    "masked": {"csv": ROOT / "data" / "masked_release" / "masked_inventory_panel.csv", "runs": ("run-m1", "run-m2", "run-m3")},
}
LEGACY = ("sap_static", "universal_rq", "or_cold", "or_erp_floor", "or_sba", "or_empirical", "or_tuned")
PRIMARY_ARMS = ("A1_fill_rq", "A3_tuned_rq", "A4_tuned_ss")
DIAGNOSTIC_ARMS = ("A5_oracle_rq", "A5_oracle_ss")

_G: dict = {}


def _work(key: str) -> list[dict]:
    from inventory_llm import trackA
    it = trackA.build_item(key, _G["grouped"][key], _G["valid_end"])
    return trackA.evaluate_item(it) if it is not None else []


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--panel", choices=PANELS, required=True)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    cfg = PANELS[args.panel]
    os.environ["INVENTOR_DATA_CSV"] = str(cfg["csv"])

    from inventory_llm import core, policy_backtest, trackA  # noqa: E402

    out = Path(args.out) if args.out else ROOT / "outputs" / "trackA" / args.panel
    out.mkdir(parents=True, exist_ok=True)

    grouped = core.load_grouped_rows()
    valid_end = core.validation_end(grouped)
    keys = core.eligible_item_keys(grouped)
    if args.limit:
        keys = keys[: args.limit]

    # --- LLM policies (frozen artifacts) and cohort ---------------------------------------------------------
    items: dict[str, trackA.Item] = {}
    llm: dict[str, dict[str, dict]] = {r: {} for r in cfg["runs"]}
    for key in keys:
        it = trackA.build_item(key, grouped[key], valid_end)
        if it is None:
            continue
        pols = {}
        for run in cfg["runs"]:
            path = ROOT / "outputs" / "runs" / run / "agentic_runs" / key / "output.json"
            if not path.exists():
                break
            art = json.loads(path.read_text(encoding="utf-8"))
            pol = policy_backtest._llm_policy(art, it.stats) if isinstance(art, dict) else None
            if pol is None:
                break
            pols[run] = pol
        else:
            items[key] = it
            for run, pol in pols.items():
                llm[run][key] = pol
    cohort = sorted(items)
    print(f"panel={args.panel} eligible={len(keys)} cohort(all runs valid, comparators feasible)={len(cohort)}")

    # --- legacy arms and LLM replay with the legacy simulator (hard-limit replay) ------------------------------
    legacy_rows, llm_rows = [], []
    for key in cohort:
        it = items[key]
        stats = it.stats
        init = it.init_test
        pols = {
            "sap_static": core.make_sap_policy(stats), "universal_rq": core.make_rq_policy(stats),
            "or_cold": core.make_cold_rq_policy(stats), "or_erp_floor": core.make_erp_floor_rq_policy(stats),
            "or_sba": core.make_sba_rq_policy(it.train_rows, stats),
            "or_empirical": core.make_empirical_rq_policy(it.train_rows, stats),
            "or_tuned": core.make_tuned_rq_policy(it.train_rows, stats),
        }
        for arm, pol in pols.items():
            proj = core.project_policy_to_feasibility(pol, stats)
            if proj is None:
                continue
            r = core.simulate(it.test_rows, proj, stats, init, enforce_capacity=True)
            legacy_rows.append({"item": key, "plant": it.plant, "arm": arm, "fill": r["fill_rate_pct"] / 100.0,
                                "cost": r["total_cost"], "orders": r["num_orders"], "stockout_days": r["stockout_days"],
                                "demand": r["total_demand"]})
        for run in cfg["runs"]:
            r = core.simulate(it.test_rows, llm[run][key], stats, init, enforce_capacity=True)
            llm_rows.append({"item": key, "plant": it.plant, "run": run, "fill": r["fill_rate_pct"] / 100.0,
                             "cost": r["total_cost"], "orders": r["num_orders"], "stockout_days": r["stockout_days"],
                             "demand": r["total_demand"]})

    # --- new arms ------------------------------------------------------------------------------------------------
    _G["grouped"], _G["valid_end"] = grouped, valid_end
    ctx = mp.get_context("fork")
    with ctx.Pool(args.workers) as pool:
        new_rows = [r for chunk in pool.map(_work, cohort, chunksize=4) for r in chunk]

    def dump(name: str, rows: list[dict]) -> None:
        with open(out / name, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)

    dump("arms_swept.csv", new_rows)
    dump("legacy_arms.csv", legacy_rows)
    dump("llm_items.csv", llm_rows)

    # --- arrays ---------------------------------------------------------------------------------------------------
    idx = {k: i for i, k in enumerate(cohort)}
    plants = np.array([items[k].plant for k in cohort])
    demand = np.array([sum(items[k].test) for k in cohort])
    betas = trackA.BETAS
    arms_all = PRIMARY_ARMS + DIAGNOSTIC_ARMS
    fill = {a: np.zeros((len(cohort), len(betas))) for a in arms_all}
    cost = {a: np.zeros((len(cohort), len(betas))) for a in arms_all}
    for r in new_rows:
        fill[r["arm"]][idx[r["item"]], betas.index(r["beta"])] = r["fill"]
        cost[r["arm"]][idx[r["item"]], betas.index(r["beta"])] = r["cost"]
    llm_fill = {run: np.zeros(len(cohort)) for run in cfg["runs"]}
    llm_cost = {run: np.zeros(len(cohort)) for run in cfg["runs"]}
    for r in llm_rows:
        llm_fill[r["run"]][idx[r["item"]]] = r["fill"]
        llm_cost[r["run"]][idx[r["item"]]] = r["cost"]

    # --- curves ---------------------------------------------------------------------------------------------------
    curves = {a: {"beta": list(betas), "mean_fill": fill[a].mean(0).tolist(), "mean_cost": cost[a].mean(0).tolist(),
                  "wfill": ((fill[a] * demand[:, None]).sum(0) / demand.sum()).tolist()} for a in arms_all}
    legacy_pts = {}
    for arm in LEGACY:
        rows = [r for r in legacy_rows if r["arm"] == arm]
        if rows:
            legacy_pts[arm] = {"n": len(rows), "mean_fill": float(np.mean([r["fill"] for r in rows])),
                               "mean_cost": float(np.mean([r["cost"] for r in rows]))}
    llm_pts = {run: {"mean_fill": float(llm_fill[run].mean()), "mean_cost": float(llm_cost[run].mean()),
                     "wfill": float((llm_fill[run] * demand).sum() / demand.sum())} for run in cfg["runs"]}

    # --- matched service --------------------------------------------------------------------------------------------
    def ms(mask: np.ndarray, run: str, arm: str, weighted: bool = False, winsor: float | None = None) -> dict:
        return trackA.matched_service(llm_fill[run][mask], llm_cost[run][mask], fill[arm][mask], cost[arm][mask],
                                      demand[mask] if weighted else None, winsor=winsor)

    llm_fill["run_avg"] = np.mean([llm_fill[r] for r in cfg["runs"]], axis=0)   # LLM averaged over the three generations per pair
    llm_cost["run_avg"] = np.mean([llm_cost[r] for r in cfg["runs"]], axis=0)
    allmask = np.ones(len(cohort), bool)
    matched: dict = {"cohort_n": len(cohort), "panel": args.panel, "runs": list(cfg["runs"]), "primary": {}, "volume_weighted": {}, "winsorised_99": {}, "median_pair_cost_ratio": {},
                     "per_plant": {}, "leave_one_plant_out": {}, "diagnostic_oracle": {}}
    for run in cfg["runs"]:
        matched["primary"][run] = {a: ms(allmask, run, a) for a in PRIMARY_ARMS}
        matched["volume_weighted"][run] = {a: ms(allmask, run, a, True) for a in PRIMARY_ARMS}
        matched["winsorised_99"][run] = {a: ms(allmask, run, a, winsor=0.99) for a in PRIMARY_ARMS}
        matched["diagnostic_oracle"][run] = {a: ms(allmask, run, a) for a in DIAGNOSTIC_ARMS}
        for p in sorted(set(plants)):
            m = plants == p
            matched["per_plant"].setdefault(run, {})[p] = {"n": int(m.sum()), **{a: ms(m, run, a) for a in PRIMARY_ARMS}}
            matched["leave_one_plant_out"].setdefault(run, {})[p] = {"n": int((~m).sum()), **{a: ms(~m, run, a) for a in PRIMARY_ARMS}}
    matched["run_avg"] = {"primary": {a: ms(allmask, "run_avg", a) for a in PRIMARY_ARMS},
                          "winsorised_99": {a: ms(allmask, "run_avg", a, winsor=0.99) for a in PRIMARY_ARMS},
                          "diagnostic_oracle": {a: ms(allmask, "run_avg", a) for a in DIAGNOSTIC_ARMS},
                          "per_plant_winsorised_99": {p: {"n": int((plants == p).sum()), **{a: ms(plants == p, "run_avg", a, winsor=0.99) for a in PRIMARY_ARMS}} for p in sorted(set(plants))},
                          "per_plant": {p: {"n": int((plants == p).sum()), **{a: ms(plants == p, "run_avg", a) for a in PRIMARY_ARMS}} for p in sorted(set(plants))},
                          "llm_mean_fill": float(llm_fill["run_avg"].mean()), "llm_mean_cost": float(llm_cost["run_avg"].mean()),
                          "legacy_matched_primary": {}}
    for arm in LEGACY:
        rows = {r["item"]: r for r in legacy_rows if r["arm"] == arm}
        if len(rows) == len(cohort):
            f = np.array([rows[k]["fill"] for k in cohort]); c = np.array([rows[k]["cost"] for k in cohort])
            matched["run_avg"]["legacy_matched_primary"][arm] = {"mean_fill": float(f.mean()), "mean_cost": float(c.mean())}
    matched["mean_over_runs"] = {
        a: {"diff": _nanmean([matched["primary"][r][a]["diff"] for r in cfg["runs"]]),
            "rel_diff": _nanmean([matched["primary"][r][a]["rel_diff"] for r in cfg["runs"]])} for a in PRIMARY_ARMS}

    report = {
        "protocol": "docs/track_a_protocol.md (draft v0; exploratory, origin 1 already seen)",
        "panel": args.panel, "train_cutoff": core.TRAIN_CUTOFF, "valid_end": valid_end,
        "release_rule": "hard-limit replay (enforce_capacity=True)", "search_budget": trackA.SEARCH_BUDGET,
        "betas": list(betas), "bootstrap": {"resamples": trackA.BOOT_RESAMPLES, "seed": trackA.BOOT_SEED, "unit": "material-plant pair"},
        "cohort_n": len(cohort), "eligible_n": len(keys), "plants": {p: int((plants == p).sum()) for p in sorted(set(plants))},
        "curves": curves, "legacy_points": legacy_pts, "llm_points": llm_pts, "matched_service": matched,
        "notes": ["A5 uses the test window and is a diagnostic bound, never a comparator.",
                  "A1/A3/A4 use pre-cutoff history only; A3/A4 search the last 250 working observations before the cutoff.",
                  "Fill is mean of per-pair fill; volume_weighted uses demand weights. Out-of-range = LLM fill outside the swept range (NaN)."],
    }
    (out / "trackA_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    _figure(out, report)
    _summary(report)


def _nanmean(xs: list) -> float:
    v = [x for x in xs if x == x]
    return float(np.mean(v)) if v else float("nan")


def _figure(out: Path, rep: dict) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(6.6, 4.4))
    style = {"A1_fill_rq": ("tab:blue", "-", "A1 fill-rate (r,Q)"), "A3_tuned_rq": ("tab:green", "-", "A3 tuned (r,Q)"),
             "A4_tuned_ss": ("tab:orange", "-", "A4 tuned (s,S)"), "A5_oracle_rq": ("grey", ":", "A5 hindsight (r,Q), diagnostic")}
    for arm, (c, ls, lab) in style.items():
        cv = rep["curves"][arm]
        ax.plot(np.array(cv["mean_fill"]) * 100, cv["mean_cost"], ls, color=c, marker="o", ms=3, label=lab)
    marks = {"sap_static": "s", "universal_rq": "^", "or_sba": "v", "or_empirical": "D", "or_tuned": "P"}
    for arm, mk in marks.items():
        p = rep["legacy_points"].get(arm)
        if p:
            ax.scatter(p["mean_fill"] * 100, p["mean_cost"], marker=mk, color="black", s=28, zorder=5)
            ax.annotate(arm, (p["mean_fill"] * 100, p["mean_cost"]), fontsize=6, xytext=(3, 3), textcoords="offset points")
    for i, (run, p) in enumerate(rep["llm_points"].items()):
        ax.scatter(p["mean_fill"] * 100, p["mean_cost"], marker="*", color="tab:red", s=90, zorder=6,
                   label="LLM runs" if i == 0 else None)
    ax.set_xlabel("out-of-sample mean fill rate (%)")
    ax.set_ylabel("mean cost per pair (holding + ordering)")
    ax.set_title(f"Cost-service frontier, {rep['panel']} panel (n={rep['cohort_n']})", fontsize=9)
    ax.legend(fontsize=6.5)
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(out / "frontier.png", dpi=200)
    fig.savefig(out / "frontier.pdf")
    plt.close(fig)


def _summary(rep: dict) -> None:
    print(f"cohort n={rep['cohort_n']}")
    for run, p in rep["llm_points"].items():
        print(f"  {run}: fill {100 * p['mean_fill']:.2f}%  cost {p['mean_cost']:.1f}")
    for arm, p in rep["legacy_points"].items():
        print(f"  {arm:14s} fill {100 * p['mean_fill']:.2f}%  cost {p['mean_cost']:.1f}")
    for arm in PRIMARY_ARMS + DIAGNOSTIC_ARMS:
        cv = rep["curves"][arm]
        print(f"  {arm}: " + "  ".join(f"{100 * f:.1f}%/{c:.0f}" for f, c in zip(cv["mean_fill"], cv["mean_cost"])))
    for run, d in rep["matched_service"]["primary"].items():
        for arm, m in d.items():
            print(f"  {run} vs {arm}: diff {m['diff']:.1f} [{m['ci95'][0]:.1f},{m['ci95'][1]:.1f}] rel {100 * m['rel_diff']:+.1f}% in_range={m['in_range']}")


if __name__ == "__main__":
    main()
