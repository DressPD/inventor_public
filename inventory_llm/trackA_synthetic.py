"""Synthetic testbed for Track A (no LLM): where do MOQ and storage limits bind, and how far are the classical
baselines from the best constant (r,Q) of the same model?

Demand: compound Bernoulli-size-Poisson per working day, D_t = B_t * (1 + Poisson(m - 1)), B_t ~ Bernoulli(p).
Lead time: fixed integer lam. Lost sales, daily review, hard-limit release (as in the paper).
The reference is the *oracle-by-grid* (r,Q): a grid of (r,Q) replayed on one very long path of the same process;
its lower envelope of (fill, cost) is the benchmark frontier. It is a benchmark for constant (r,Q), not a global optimum
of the MDP; the gap statement is therefore "relative to the best constant (r,Q) in the grid", and we say so in the paper.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from . import core, trackA


@dataclass(frozen=True)
class Setting:
    p: float            # probability of a demand occurrence on a working day
    m: float            # mean size given occurrence (>= 1)
    lam: int            # lead time in working days
    moq_mult: float     # MOQ as a multiple of EOQ (1.0 => MOQ equals EOQ-ish; 0 => MOQ = 1)
    cap_mult: float     # storage limit as a multiple of (EOQ + mean lead-time demand + 2 sd); 0 => no limit
    h: float = 12.0     # annual holding cost per unit
    K: float = 75.0     # fixed ordering cost

    @property
    def mean_demand(self) -> float:
        return self.p * self.m

    @property
    def var_demand(self) -> float:
        # E[D^2] - E[D]^2 with D = B*(1+X), X~Poisson(m-1): E[(1+X)^2] = 1 + 2(m-1) + (m-1) + (m-1)^2
        e2 = 1 + 3 * (self.m - 1) + (self.m - 1) ** 2
        return self.p * e2 - self.mean_demand ** 2


def draw(setting: Setting, n: int, rng: np.random.Generator) -> np.ndarray:
    occ = rng.random(n) < setting.p
    size = 1 + rng.poisson(max(setting.m - 1.0, 0.0), n)
    return np.where(occ, size, 0).astype(float)


def eoq(setting: Setting) -> int:
    d = setting.mean_demand * core.ANNUAL_WORKING_DAYS
    return max(1, int(math.ceil(math.sqrt(2 * setting.K * d / setting.h))))


def derived(setting: Setting) -> tuple[int, int]:
    q0 = eoq(setting)
    moq = 1 if setting.moq_mult <= 0 else max(1, int(round(setting.moq_mult * q0)))
    ltd_mean = setting.mean_demand * setting.lam
    ltd_sd = math.sqrt(setting.lam * setting.var_demand)
    cap = 0 if setting.cap_mult <= 0 else int(math.ceil(setting.cap_mult * (max(q0, moq) + ltd_mean + 2 * ltd_sd)))
    cap = max(cap, moq) if cap else 0
    return moq, cap


def make_item(setting: Setting, history: np.ndarray, test: np.ndarray) -> trackA.Item:
    moq, cap = derived(setting)
    mu = float(history.mean())
    stats = {"mean_daily_demand": mu, "annual_holding_cost_per_unit": setting.h, "ordering_cost": setting.K, "moq": moq,
             "max_storage_units": cap, "mean_lead_time": float(setting.lam), "service_level": 0.95}
    q = core._order_quantity(stats)
    return trackA.Item(key="SYN", plant="SYN", stats=stats, train_rows=[], test_rows=[], wd_hist=history,
                       window=list(history[-core.TUNING_WINDOW_WORKING_DAYS:]), test=list(test), lam=setting.lam,
                       cap=cap, moq=moq, h=setting.h, K=setting.K, init_test=q, init_window=q)


def oracle_frontier(setting: Setting, rng: np.random.Generator, n: int = 20000, n_r: int = 36, q_mults=(0.5, 0.75, 1.0, 1.5, 2.0, 3.0)):
    """Lower envelope of (fill, cost) over a grid of constant (r,Q) on one long path of the same process."""
    path = draw(setting, n, rng)
    moq, cap = derived(setting)
    q0 = max(moq, eoq(setting))
    ltd = setting.mean_demand * setting.lam
    sd = math.sqrt(setting.lam * setting.var_demand)
    r_hi = int(math.ceil(ltd + 5 * sd + q0))
    pts = []
    for r in np.unique(np.linspace(0, r_hi, n_r).astype(int)):
        for qm in q_mults:
            q = max(moq, int(round(qm * q0)))
            if cap:
                q = min(q, cap)
            res = trackA.fast_sim(path, setting.lam, int(r), q, None, cap, True, q, setting.h, setting.K)
            pts.append((res["fill"], res["cost"] * core.ANNUAL_WORKING_DAYS / n))  # cost per 250 working days
    pts.sort()
    fills = np.array([p[0] for p in pts])
    costs = np.array([p[1] for p in pts])
    env = np.minimum.accumulate(costs[::-1])[::-1]     # cheapest cost among points with at least this fill
    return fills, env


def frontier_cost(fills: np.ndarray, env: np.ndarray, x: float) -> float:
    if x > fills.max() or x < fills.min():
        return float("nan")
    return float(np.interp(x, fills, env))


def run_setting(setting: Setting, reps: int = 30, betas=(0.95, 0.98), seed: int = 0, hist_len: int = 750, test_len: int = 5000) -> dict:
    rng = np.random.default_rng(seed)
    fills, env = oracle_frontier(setting, np.random.default_rng(seed + 10_000))
    out: dict[str, list] = {f"{a}@{b}": [] for a in ("A1", "A3", "A4") for b in betas}
    bind = []
    for _ in range(reps):
        hist = draw(setting, hist_len, rng)
        test = draw(setting, test_len, rng)
        it = make_item(setting, hist, test)
        for b in betas:
            for name, fn in (("A1", trackA.a1_fill_rate_rq), ("A3", trackA.a3_tuned_rq), ("A4", trackA.a4_tuned_ss)):
                p = fn(it, b)
                res = trackA.replay_test(it, p["rop"], p["oq"], p["out_to"])
                ref = frontier_cost(fills, env, res["fill"])
                out[f"{name}@{b}"].append((res["fill"], res["cost"] * core.ANNUAL_WORKING_DAYS / test_len, ref))
                if name == "A1" and b == betas[0]:
                    bind.append(res["days_over_cap"] / max(res["n_days"], 1))
    summary = {}
    for k, rows in out.items():
        arr = np.array(rows)
        ok = ~np.isnan(arr[:, 2]) & (arr[:, 2] > 0)
        summary[k] = {"mean_fill": float(arr[:, 0].mean()), "mean_cost": float(arr[:, 1].mean()),
                      "mean_gap_pct": float(100 * np.mean(arr[ok, 1] / arr[ok, 2] - 1)) if ok.any() else float("nan"),
                      "n_matched": int(ok.sum())}
    moq, cap = derived(setting)
    return {"setting": setting.__dict__ | {"moq": moq, "cap": cap, "eoq": eoq(setting)}, "reps": reps, "arms": summary,
            "oracle_fill_range": [float(fills.min()), float(fills.max())]}
