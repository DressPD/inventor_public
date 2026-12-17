"""Track A: classical (r,Q) / (s,S) benchmark arms and matched-service evaluation.

No new optimisation algorithm is introduced. Every arm below is a textbook policy
class (Hadley-Whitin / Zipkin: continuous-review (r,Q); Scarf: (s,S)) with a
textbook parameter rule (fill-rate approximation on the empirical lead-time demand)
or a budgeted simulation search on pre-cutoff data. The LLM is a competing
*proposal generator* for the same parameters, compared at equal out-of-sample
service (matched-service evaluation).

``fast_sim`` is an array re-implementation of ``core.simulate`` (daily working-day
review, lost sales, hard storage limit, order arrival ``lam`` working days after
release). ``tests/test_trackA.py`` checks it against ``core.simulate`` on random
paths, so it also serves as a second implementation of the model in the paper.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Callable, Sequence

import numpy as np

from . import core

BETAS: tuple[float, ...] = (0.90, 0.92, 0.95, 0.97, 0.98, 0.99, 0.995, 0.997, 0.998, 0.999)
SEARCH_BOX = 3.0  # search box: parameters limited to [0, SEARCH_BOX x seed value] (added after exploratory look, see protocol deviations)
SEARCH_BUDGET = len(core.TUNING_RESERVE_Z) * len(core.TUNING_ORDER_MULTIPLES)  # 85, equal to the legacy grid
BOOT_RESAMPLES = 5000
BOOT_SEED = 20261207


# ----------------------------------------------------------------------------- simulator
def fast_sim(
    demand: Sequence[float],
    lam: int,
    rop: int,
    oq: int,
    out_to: int | None,
    cap: int,
    enforce: bool,
    init: float,
    h_annual: float,
    K: float,
    order_cap: int | None = None,
    multi_lot: bool = False,
    lot: int | None = None,
) -> dict[str, float]:
    """Daily working-observation replay, identical in semantics to ``core.simulate``."""
    n = len(demand)
    pipe = [0.0] * (n + lam + 2)
    inv = float(init)
    on_order = 0.0
    total = served = inv_sum = short = 0.0
    orders = stock_days = over = clipped = 0
    min_release = math.inf
    ordered = 0.0
    off_lot = 0
    if lot and out_to is None:                           # R3: Q is a whole number of lots, at most what C holds
        oq = lot * max(1, math.ceil(oq / lot))
        if cap > 0 and oq > cap:
            oq = lot * max(1, cap // lot)
    for t in range(n):
        a = pipe[t]
        if a:
            inv += a
            on_order -= a
        if cap > 0 and inv > cap:
            over += 1
        d = demand[t]
        total += d
        ful = d if d < inv else inv
        served += ful
        inv -= ful
        if ful < d:
            stock_days += 1
            short += d - ful
        pos = inv + on_order
        if pos <= rop:
            q = max(0, int(out_to - pos)) if out_to is not None else oq
            if (multi_lot or lot) and out_to is None and oq > 0:      # (r,nQ): smallest multiple lifting position above r
                q = oq * (int((rop - pos) // oq) + 1)
            if lot and out_to is not None:
                q = lot * math.ceil(max(0.0, out_to - pos) / lot - 1e-9)
            capped = order_cap is not None and q > order_cap
            if capped:
                q = order_cap
            if enforce and cap > 0:
                if lot:
                    q = min(q, lot * max(0, math.floor((cap - pos) / lot + 1e-9)))
                else:
                    q = min(q, max(0, cap - int(pos)))
            if q > 0:
                pipe[t + lam] += q
                on_order += q
                orders += 1
                clipped += capped
                min_release = min(min_release, q)
                ordered += q
                off_lot += bool(lot and q % lot)
        inv_sum += inv
    holding = inv_sum * h_annual / core.ANNUAL_WORKING_DAYS
    return {
        "fill": (served / total) if total else 1.0,
        "cost": holding + orders * K,
        "holding": holding,
        "orders": orders,
        "stockout_days": stock_days,
        "shortage_units": short,
        "demand": total,
        "days_over_cap": over,
        "n_days": n,
        "capped_orders": clipped,
        "min_release": min_release,
        "ordered_units": ordered,
        "off_lot_releases": off_lot,
    }


# ----------------------------------------------------------------------------- item context
@dataclass
class Item:
    key: str
    plant: str
    stats: dict[str, Any]
    train_rows: list
    test_rows: list
    wd_hist: np.ndarray          # working-day demand before cutoff
    window: list[float]          # last TUNING_WINDOW_WORKING_DAYS working observations (search window)
    test: list[float]            # working-day demand after cutoff
    lam: int
    cap: int
    moq: int
    h: float
    K: float
    init_test: int
    init_window: int
    multi_lot: bool = False      # (r,nQ) release for (r,Q) policies, protocol deviation 11
    lot: int | None = None       # whole-lot ordering unit (R3), protocol deviation 12


def build_item(key: str, rows: list, valid_end: str | None) -> Item | None:
    train, test = core.split_rows(rows, core.TRAIN_CUTOFF, valid_end)
    stats = core.compute_stats(train)
    rq = core.project_policy_to_feasibility(core.make_rq_policy(stats), stats)
    if rq is None:
        return None
    cap = int(stats["max_storage_units"])
    moq = int(stats["moq"])
    if cap and cap < moq:
        return None
    wd = np.array([core.demand(r) for r in train if core.is_working_day(r)], dtype=float)
    if wd.size == 0:
        wd = np.zeros(1)
    window = [core.demand(r) for r in train if core.is_working_day(r)][-core.TUNING_WINDOW_WORKING_DAYS:]
    tdem = [core.demand(r) for r in test if core.is_working_day(r)]
    fallback = rq["rop"] + rq["oq"]
    return Item(
        key=key, plant=key.split("__", 1)[0], stats=stats, train_rows=train, test_rows=test, wd_hist=wd,
        window=window, test=tdem, lam=max(1, int(round(stats["mean_lead_time"]))), cap=cap, moq=moq,
        h=stats["annual_holding_cost_per_unit"], K=stats["ordering_cost"],
        init_test=core.opening_inventory(test, fallback), init_window=fallback,
    )


def _qty(it: Item) -> int:
    q = core._order_quantity(it.stats)
    if it.lot:
        q = it.lot * math.ceil(q / it.lot)
        return it.lot * max(1, it.cap // it.lot) if it.cap and q > it.cap else q
    return min(q, it.cap) if it.cap else q


def replay_test(it: Item, rop: int, q: int, out_to: int | None = None) -> dict[str, float]:
    return fast_sim(it.test, it.lam, rop, q, out_to, it.cap, True, it.init_test, it.h, it.K, multi_lot=it.multi_lot, lot=it.lot)


def replay_window(it: Item, rop: int, q: int, out_to: int | None = None) -> dict[str, float]:
    return fast_sim(it.window, it.lam, rop, q, out_to, it.cap, True, it.init_window, it.h, it.K, multi_lot=it.multi_lot, lot=it.lot)


# ----------------------------------------------------------------------------- A1 fill-rate (r,Q)
def ltd_samples(it: Item) -> np.ndarray:
    """Overlapping lam-day demand sums from pre-cutoff working-day history (empirical lead-time demand)."""
    wd, lam = it.wd_hist, it.lam
    if wd.size < lam:
        return np.array([wd.sum() * lam / max(wd.size, 1)])
    c = np.concatenate(([0.0], np.cumsum(wd)))
    return c[lam:] - c[:-lam]


def _n_of(samples: np.ndarray, x: float) -> float:
    return float(np.mean(np.maximum(samples - x, 0.0)))


def fill_rate_rop(it: Item, beta: float, q: int | None = None) -> int:
    """Smallest integer r whose approximate fill 1 - [n(r) - n(r+Q)]/Q reaches beta (n = expected excess of lead-time demand)."""
    q = _qty(it) if q is None else q
    s = ltd_samples(it)
    lo, hi = 0, int(math.ceil(s.max())) + 1
    def fill(r: int) -> float:
        return 1.0 - (_n_of(s, r) - _n_of(s, r + q)) / q
    if fill(hi) < beta:
        return hi
    while lo < hi:
        mid = (lo + hi) // 2
        if fill(mid) >= beta:
            hi = mid
        else:
            lo = mid + 1
    return lo


def a1_fill_rate_rq(it: Item, beta: float) -> dict[str, Any]:
    q = _qty(it)
    return {"rop": fill_rate_rop(it, beta, q), "oq": q, "out_to": None}


# ----------------------------------------------------------------------------- pattern search (A3, A4, A5)
def _score(res: dict[str, float], beta: float) -> tuple[int, float]:
    return (0, res["cost"]) if res["fill"] >= beta else (1, -res["fill"])


def _clip_rq(it: Item, r: int, q: int) -> tuple[int, int]:
    q = max(it.moq, q)
    if it.cap:
        q = min(q, it.cap)
    return max(0, r), q


def _clip_ss(it: Item, s: int, S: int) -> tuple[int, int]:
    s = max(0, s)
    S = max(S, s + it.moq)
    return s, S


def pattern_search(
    evaluate: Callable[[int, int], dict[str, float]],
    x0: tuple[int, int],
    clip: Callable[[int, int], tuple[int, int]],
    beta: float,
    budget: int = SEARCH_BUDGET,
) -> tuple[tuple[int, int], int]:
    """First-improvement pattern search on two integer parameters, at most ``budget`` evaluations, step halving."""
    cur = clip(*x0)
    best = _score(evaluate(*cur), beta)
    used, step = 1, 0.5
    while used < budget and step >= 1 / 32:
        improved = False
        for d0, d1 in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            if used >= budget:
                break
            a = cur[0] + d0 * max(1, round(cur[0] * step))
            b = cur[1] + d1 * max(1, round(cur[1] * step))
            cand = clip(a, b)
            if cand == cur:
                continue
            key = _score(evaluate(*cand), beta)
            used += 1
            if key < best:
                cur, best, improved = cand, key, True
                break
        if not improved:
            step /= 2
    return cur, used


def a3_tuned_rq(it: Item, beta: float, oracle: bool = False) -> dict[str, Any]:
    seed = a1_fill_rate_rq(it, beta)
    ev = (lambda r, q: replay_test(it, r, q)) if oracle else (lambda r, q: replay_window(it, r, q))
    r_max, q_max = int(SEARCH_BOX * max(seed["rop"], 1)), max(it.moq, int(SEARCH_BOX * seed["oq"]))
    def clip(a: int, b: int) -> tuple[int, int]:
        a, b = _clip_rq(it, a, b)
        return min(a, r_max), min(b, q_max)
    (r, q), used = pattern_search(ev, (seed["rop"], seed["oq"]), clip, beta)
    return {"rop": r, "oq": q, "out_to": None, "evals": used}


def a4_tuned_ss(it: Item, beta: float, oracle: bool = False) -> dict[str, Any]:
    seed = a1_fill_rate_rq(it, beta)
    s0, S0 = seed["rop"], seed["rop"] + seed["oq"]
    s_max, S_max = int(SEARCH_BOX * max(s0, 1)), max(it.moq + 1, int(SEARCH_BOX * S0))
    def clip(s: int, S: int) -> tuple[int, int]:
        s = min(s, s_max)
        S = min(S, S_max)
        s, S = _clip_ss(it, s, S)
        if it.cap and S > it.cap:
            S = it.cap
            s = min(s, S - it.moq)
        return max(0, s), S
    def ev(s: int, S: int) -> dict[str, float]:
        f = replay_test if oracle else replay_window
        return f(it, s, S - s, S)
    (s, S), used = pattern_search(ev, clip(s0, S0), clip, beta)
    return {"rop": s, "oq": S - s, "out_to": S, "evals": used}


# ----------------------------------------------------------------------------- A2 capped (s,S), protocol deviation 10
def _replay_capped(it: Item, demand: list[float], init: int, s: int, S: int, u: int) -> dict[str, float]:
    return fast_sim(demand, it.lam, s, S - s, S, it.cap, True, init, it.h, it.K, order_cap=u)


def replay_test_capped(it: Item, s: int, S: int, u: int) -> dict[str, float]:
    return _replay_capped(it, it.test, it.init_test, s, S, u)


def pattern_search_3(
    evaluate: Callable[[int, int, int], dict[str, float]],
    x0: tuple[int, int, int],
    clip: Callable[[int, int, int], tuple[int, int, int]],
    beta: float,
    budget: int = SEARCH_BUDGET,
) -> tuple[tuple[int, int, int], int]:
    """As ``pattern_search`` for three parameters; ``budget`` counts evaluations after the start point."""
    cur = clip(*x0)
    best = _score(evaluate(*cur), beta)
    used, step = 0, 0.5
    while used < budget and step >= 1 / 32:
        improved = False
        for dim, sign in ((i, sg) for i in range(3) for sg in (1, -1)):
            if used >= budget:
                break
            moved = list(cur)
            moved[dim] += sign * max(1, round(cur[dim] * step))
            cand = clip(*moved)
            if cand == cur:
                continue
            key = _score(evaluate(*cand), beta)
            used += 1
            if key < best:
                cur, best, improved = cand, key, True
                break
        if not improved:
            step /= 2
    return cur, used


def a2_capped_ss(it: Item, beta: float) -> dict[str, Any]:
    start = a4_tuned_ss(it, beta)
    seed = a1_fill_rate_rq(it, beta)
    s0, S0 = seed["rop"], seed["rop"] + seed["oq"]
    s_max, S_max = int(SEARCH_BOX * max(s0, 1)), max(it.moq + 1, int(SEARCH_BOX * S0))
    def clip(s: int, S: int, u: int) -> tuple[int, int, int]:   # s and S exactly as in A4, then M <= u <= S
        s, S = _clip_ss(it, min(s, s_max), min(S, S_max))
        if it.cap and S > it.cap:
            S = it.cap
            s = min(s, S - it.moq)
        return max(0, s), S, min(max(u, it.moq), S)
    def ev(s: int, S: int, u: int) -> dict[str, float]:
        return _replay_capped(it, it.window, it.init_window, s, S, u)
    (s, S, u), used = pattern_search_3(ev, (start["rop"], start["out_to"], start["out_to"]), clip, beta)
    return {"rop": s, "oq": S - s, "out_to": S, "order_cap": u, "evals": start["evals"] + used}


# ----------------------------------------------------------------------------- proposal screens, protocol deviation 11
def storage_screen(r: int, q: int, cap: int, moq: int) -> tuple[int, int] | None:
    """(r, Q) satisfying r + Q <= C (unchanged if it already does or C = 0), Q reduced if needed; None = escalate."""
    if not cap or r + q <= cap:
        return r, q
    return (r, cap - r) if cap - r >= moq else None


ARMS: dict[str, Callable[[Item, float], dict[str, Any]]] = {
    "A1_fill_rq": a1_fill_rate_rq,
    "A3_tuned_rq": a3_tuned_rq,
    "A4_tuned_ss": a4_tuned_ss,
    "A5_oracle_rq": lambda it, b: a3_tuned_rq(it, b, oracle=True),   # diagnostic only, uses test window
    "A5_oracle_ss": lambda it, b: a4_tuned_ss(it, b, oracle=True),   # diagnostic only, uses test window
}


def evaluate_item(it: Item, betas: Sequence[float] = BETAS) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for arm, fn in ARMS.items():
        for b in betas:
            p = fn(it, b)
            res = replay_test(it, p["rop"], p["oq"], p["out_to"])
            out.append({"item": it.key, "plant": it.plant, "arm": arm, "beta": b, "rop": p["rop"], "oq": p["oq"],
                        "out_to": p["out_to"], **{k: res[k] for k in ("fill", "cost", "orders", "stockout_days",
                                                                       "demand", "days_over_cap")}})
    return out


# ----------------------------------------------------------------------------- matched service
def interp_cost(fill_pts: np.ndarray, cost_pts: np.ndarray, x: float) -> float:
    """Linear interpolation on the arm's cost-fill curve (points sorted by fill); NaN outside the swept range."""
    order = np.argsort(fill_pts, kind="stable")
    fx, cy = fill_pts[order], cost_pts[order]
    if x < fx[0] - 1e-12 or x > fx[-1] + 1e-12:
        return float("nan")
    return float(np.interp(x, fx, cy))


def matched_service(
    llm_fill: np.ndarray, llm_cost: np.ndarray,
    arm_fill: np.ndarray, arm_cost: np.ndarray,          # shape (n_items, n_betas)
    weights: np.ndarray | None = None,
    resamples: int = BOOT_RESAMPLES, seed: int = BOOT_SEED,
    winsor: float | None = None,
) -> dict[str, Any]:
    """LLM mean cost minus the arm's curve cost interpolated at the LLM's mean fill; paired bootstrap over items."""
    n = llm_fill.shape[0]
    if winsor is not None:  # cap every cost column at its own winsor-quantile (robustness to heavy-tailed pair costs)
        llm_cost = np.minimum(llm_cost, np.quantile(llm_cost, winsor))
        arm_cost = np.minimum(arm_cost, np.quantile(arm_cost, winsor, axis=0))
    w = np.ones(n) if weights is None else weights
    def stat(idx: np.ndarray) -> tuple[float, float, float]:
        ww = w[idx]
        lf = float(np.sum(llm_fill[idx] * ww) / np.sum(ww))
        lc = float(np.mean(llm_cost[idx]))
        fp = (arm_fill[idx] * ww[:, None]).sum(0) / ww.sum()
        cp = arm_cost[idx].mean(0)
        return lf, lc, interp_cost(fp, cp, lf)
    lf, lc, ac = stat(np.arange(n))
    rng = np.random.default_rng(seed)
    diffs = []
    for _ in range(resamples):
        idx = rng.integers(0, n, n)
        a, b, c = stat(idx)
        if not math.isnan(c):
            diffs.append(b - c)
    d = np.array(diffs)
    return {
        "llm_mean_fill": lf, "llm_mean_cost": lc, "arm_cost_at_llm_fill": ac,
        "diff": lc - ac if not math.isnan(ac) else float("nan"),
        "rel_diff": (lc / ac - 1.0) if not math.isnan(ac) and ac else float("nan"),
        "ci95": [float(np.quantile(d, 0.025)), float(np.quantile(d, 0.975))] if d.size >= 100 else [float("nan")] * 2,
        "boot_valid_share": d.size / resamples,
        "in_range": not math.isnan(ac),
    }
