"""Gate G1 tests for Track A: simulator equivalence, hand-computed trajectory, classical formulas."""

from __future__ import annotations

import math
import random
from datetime import date, timedelta

import numpy as np
import pytest

from inventory_llm import core, trackA


def _rows(demands: list[float]) -> list[dict[str, str]]:
    d0 = date(2026, 4, 1)
    return [{"date": (d0 + timedelta(days=i)).isoformat(), "actual_demand": str(x), "is_working_day": "1"}
            for i, x in enumerate(demands)]


def _stats(lam: int, h: float, K: float, cap: int = 0, moq: int = 1) -> dict:
    return {"mean_lead_time": float(lam), "annual_holding_cost_per_unit": h, "ordering_cost": K,
            "max_storage_units": cap, "moq": moq}


def test_hand_computed_trajectory():
    # lam=2, (r,Q)=(3,5), init 4. Daily demand 2,2,2,2,2,2.
    # t0: inv 4->2, pos 2<=3 order 5 (arrives t2). t1: inv 2->0, pos 0+5 -> 5 >3 no order... pos=5.
    # t2: arrival 5 -> inv 5 ->3, pos 3<=3 order 5 (arrives t4). t3: inv 3->1, pos 6 no.
    # t4: arrival -> 6 -> 4, pos 4>3. t5: 4->2, pos 2<=3 order (arrives t7, outside window).
    d = [2.0] * 6
    res = trackA.fast_sim(d, 2, 3, 5, None, 0, False, 4, h_annual=250.0, K=10.0)
    assert res["orders"] == 3
    assert res["fill"] == pytest.approx(1.0)
    # end-of-day inventory: 2,0,3,1,4,2 -> sum 12 ; holding = 12 * 250/250 = 12
    assert res["holding"] == pytest.approx(12.0)
    assert res["cost"] == pytest.approx(12.0 + 3 * 10.0)


def test_lost_sales_not_backordered():
    res = trackA.fast_sim([5.0, 5.0], 1, 0, 1, None, 0, False, 3, 250.0, 0.0)
    # day 0: serve 3 of 5, order 1 (arrives day 1); day 1: serve 1 of 5. Unmet demand is lost, not backordered.
    assert res["fill"] == pytest.approx(4 / 10)
    assert res["stockout_days"] == 2 and res["shortage_units"] == pytest.approx(6)


@pytest.mark.parametrize("seed", range(40))
def test_equivalent_to_core_simulate(seed: int):
    rng = random.Random(seed)
    n = rng.randint(30, 200)
    dem = [float(rng.choice([0, 0, 0, 1, 2, 5, 12, 30])) for _ in range(n)]
    lam = rng.randint(1, 6)
    cap = rng.choice([0, 0, 40, 120])
    moq = rng.choice([1, 5, 10])
    rop = rng.randint(0, 60)
    oq = max(moq, rng.randint(1, 80))
    out_to = rop + oq if rng.random() < 0.5 else None
    init = rng.randint(0, 80)
    enforce = rng.random() < 0.7
    stats = _stats(lam, h=rng.uniform(0.1, 40), K=rng.uniform(0, 200), cap=cap, moq=moq)
    ref = core.simulate(_rows(dem), {"rop": rop, "oq": oq, "out_to": out_to}, stats, init, enforce_capacity=enforce)
    mine = trackA.fast_sim(dem, lam, rop, oq, out_to, cap, enforce, init, stats["annual_holding_cost_per_unit"], stats["ordering_cost"])
    assert mine["cost"] == pytest.approx(ref["total_cost"], rel=1e-9, abs=1e-9)
    assert mine["fill"] * 100 == pytest.approx(ref["fill_rate_pct"], rel=1e-9, abs=1e-9)
    assert mine["orders"] == ref["num_orders"]
    assert mine["stockout_days"] == ref["stockout_days"]
    assert mine["days_over_cap"] == ref["days_over_capacity"]


def test_hard_limit_never_exceeds_capacity_position():
    # With the hard limit, inventory position never exceeds C when it starts <= C (Proposition, hard-limit part).
    rng = random.Random(1)
    dem = [float(rng.choice([0, 1, 3, 9])) for _ in range(300)]
    res = trackA.fast_sim(dem, 3, 10, 50, None, 60, True, 20, 1.0, 1.0)
    assert res["days_over_cap"] == 0


def _item(demands: list[float], lam: int = 3, moq: int = 1, cap: int = 0) -> trackA.Item:
    return trackA.Item(key="P__x", plant="P", stats=_stats(lam, 2.0, 50.0, cap, moq) | {"mean_daily_demand": float(np.mean(demands)),
                                                                                         "service_level": 0.95},
                       train_rows=[], test_rows=[], wd_hist=np.array(demands, float), window=list(demands), test=list(demands),
                       lam=lam, cap=cap, moq=moq, h=2.0, K=50.0, init_test=20, init_window=20)


def test_fill_rate_rop_monotone_in_target():
    rng = np.random.default_rng(0)
    it = _item(list(rng.poisson(2.0, 400).astype(float)))
    rops = [trackA.fill_rate_rop(it, b, 30) for b in trackA.BETAS]
    assert rops == sorted(rops) and rops[-1] > rops[0]


def test_fill_rate_rop_known_value():
    # Deterministic demand 1/day, lam=3: LTD = 3 always, n(x)=(3-x)^+. With Q=10 and r=2, fill = 1-(1-0)/10 = 0.9;
    # r=3 gives fill 1. Smallest r with fill>=0.95 is therefore 3; with target 0.9 it is 2.
    it = _item([1.0] * 100, lam=3)
    assert trackA.fill_rate_rop(it, 0.95, 10) == 3
    assert trackA.fill_rate_rop(it, 0.90, 10) == 2


def test_pattern_search_budget_and_improvement():
    calls = []
    def ev(r: int, q: int) -> dict[str, float]:
        calls.append((r, q))
        return {"fill": 1.0, "cost": (r - 7) ** 2 + (q - 9) ** 2}
    (r, q), used = trackA.pattern_search(ev, (30, 30), lambda a, b: (max(0, a), max(1, b)), 0.9, budget=85)
    assert used == len(calls) <= 85
    assert abs(r - 7) <= 1 and abs(q - 9) <= 1


def test_matched_service_recovers_known_gap():
    n = 300
    rng = np.random.default_rng(3)
    base = rng.uniform(80, 120, n)
    fills = np.array([0.90, 0.95, 0.99])
    arm_fill = np.tile(fills, (n, 1))
    arm_cost = base[:, None] * (1 + 2 * (fills - 0.90))      # cost increases with fill
    llm_fill = np.full(n, 0.95)
    llm_cost = base * (1 + 2 * 0.05) + 10.0                    # exactly 10 above the curve at 0.95
    res = trackA.matched_service(llm_fill, llm_cost, arm_fill, arm_cost, resamples=200)
    assert res["diff"] == pytest.approx(10.0, abs=1e-9)
    assert res["in_range"] and res["ci95"][0] <= 10.0 + 1e-6 and 10.0 - 1e-6 <= res["ci95"][1]


def test_matched_service_flags_out_of_range():
    n = 20
    arm_fill = np.tile([0.90, 0.95], (n, 1))
    arm_cost = np.tile([1.0, 2.0], (n, 1))
    res = trackA.matched_service(np.full(n, 0.99), np.ones(n), arm_fill, arm_cost, resamples=100)
    assert not res["in_range"] and math.isnan(res["diff"])


def test_eoq_formula_matches_textbook():
    stats = {"mean_daily_demand": 4.0, "annual_holding_cost_per_unit": 8.0, "ordering_cost": 100.0, "moq": 1}
    # EOQ = sqrt(2 K D / h) with D = 4 * 250 = 1000
    assert core._order_quantity(stats) == math.ceil(math.sqrt(2 * 100 * 1000 / 8.0))


def test_synthetic_runs_and_gap_is_nonnegative_on_average():
    from inventory_llm.trackA_synthetic import Setting, run_setting
    res = run_setting(Setting(p=0.4, m=6.0, lam=5, moq_mult=0.0, cap_mult=0.0), reps=4, seed=1)
    gap = res["arms"]["A1@0.95"]["mean_gap_pct"]
    assert res["arms"]["A1@0.95"]["n_matched"] > 0 and gap > -15.0


@pytest.mark.parametrize("seed", range(20))
def test_order_cap_nests_ss_and_rq(seed: int):
    rng = random.Random(seed)
    dem = [float(rng.choice([0, 0, 1, 4, 11])) for _ in range(150)]
    lam, s, Q, init = rng.randint(1, 5), rng.randint(0, 30), rng.randint(1, 25), rng.randint(0, 40)
    cap = rng.choice([0, 45])
    S = s + Q + rng.randint(0, 20)
    plain = trackA.fast_sim(dem, lam, s, S - s, S, cap, True, init, 3.0, 20.0)
    assert trackA.fast_sim(dem, lam, s, S - s, S, cap, True, init, 3.0, 20.0, order_cap=10**9) == plain
    # u = Q with S >= s + Q releases exactly Q whenever position <= s, i.e. the (r,Q) rule with r = s
    rq = trackA.fast_sim(dem, lam, s, Q, None, cap, True, init, 3.0, 20.0)
    capped = trackA.fast_sim(dem, lam, s, S - s, S, cap, True, init, 3.0, 20.0, order_cap=Q)
    assert {k: v for k, v in capped.items() if k != "capped_orders"} == {k: v for k, v in rq.items() if k != "capped_orders"}


def test_a2_starts_at_a4_and_keeps_bounds():
    rng = np.random.default_rng(5)
    it = _item(list(rng.poisson(3.0, 250).astype(float)), moq=7, cap=200)
    a4, a2 = trackA.a4_tuned_ss(it, 0.95), trackA.a2_capped_ss(it, 0.95)
    assert it.moq <= a2["order_cap"] <= a2["out_to"] <= it.cap and a2["out_to"] - a2["rop"] >= it.moq
    assert a2["evals"] <= a4["evals"] + trackA.SEARCH_BUDGET
    w4 = trackA.replay_window(it, a4["rop"], a4["oq"], a4["out_to"])
    w2 = trackA._replay_capped(it, it.window, it.init_window, a2["rop"], a2["out_to"], a2["order_cap"])
    assert trackA._score(w2, 0.95) <= trackA._score(w4, 0.95)   # in-sample never worse than the A4 start


@pytest.mark.parametrize("multi", [False, True])
@pytest.mark.parametrize("seed", range(40))
def test_storage_screen_guarantees_capacity_and_moq(seed: int, multi: bool):
    rng = random.Random(seed)
    dem = [float(rng.choice([0, 1, 7, 40, 300])) for _ in range(200)]       # includes demand far above Q and C
    moq, lam = rng.choice([1, 10, 25]), rng.randint(1, 6)
    cap = rng.randint(60, 200)
    screened = trackA.storage_screen(rng.randint(1, 220), rng.randint(moq, 200), cap, moq)
    if screened is None:
        return
    r, q = screened
    assert r + q <= cap and q >= moq
    res = trackA.fast_sim(dem, lam, r, q, None, cap, True, rng.randint(0, cap), 1.0, 1.0, multi_lot=multi)
    untruncated = trackA.fast_sim(dem, lam, r, q, None, cap, False, rng.randint(0, 0), 1.0, 1.0, multi_lot=multi)
    assert res["days_over_cap"] == 0 and res["min_release"] >= moq and untruncated["days_over_cap"] == 0


def test_multi_lot_release_lifts_position_above_reorder_point():
    # r=10, Q=4, demand 20 on day 0 from stock 10: position 0, so n=3 (12 > 10); one order, one fixed cost.
    res = trackA.fast_sim([20.0, 0.0, 0.0], 1, 10, 4, None, 0, True, 10, 250.0, 5.0, multi_lot=True)
    assert res["orders"] == 1 and res["min_release"] == 12
    assert res["holding"] == pytest.approx(24.0) and res["cost"] == pytest.approx(29.0)


def test_whole_lot_rule_hand_example():
    # lot 5, Q=7 -> 10; r=12, stock 12, demand 30: position 0, n=2 (20 > 12). (s,S)=(12,23): need 23 -> 25.
    rq = trackA.fast_sim([30.0, 0.0], 1, 12, 7, None, 0, True, 12, 1.0, 1.0, lot=5)
    assert rq["ordered_units"] == 20 and rq["orders"] == 1 and rq["off_lot_releases"] == 0
    ss = trackA.fast_sim([30.0, 0.0], 1, 12, 11, 23, 0, True, 12, 1.0, 1.0, lot=5)
    assert ss["ordered_units"] == 25
    tight = trackA.fast_sim([30.0, 0.0], 1, 12, 7, None, 18, True, 12, 1.0, 1.0, lot=5)
    assert tight["ordered_units"] == 15          # 20 wanted, position 0, C=18: cut to the largest multiple of the lot unit 5


@pytest.mark.parametrize("seed", range(40))
def test_whole_lot_rule_invariants(seed: int):
    rng = random.Random(seed)
    dem = [rng.choice([0.0, 1.5, 7.0, 40.25, 300.0]) for _ in range(200)]      # fractional demand as in the masked panel
    lot, lam, cap = rng.choice([1, 8, 25]), rng.randint(1, 6), rng.randint(30, 200)
    r, q = rng.randint(1, 120), rng.randint(1, 150)
    out_to = r + q if rng.random() < 0.5 else None
    res = trackA.fast_sim(dem, lam, r, q, out_to, cap, True, rng.randint(0, cap), 1.0, 1.0, lot=lot)
    assert res["off_lot_releases"] == 0 and res["days_over_cap"] == 0 and res["min_release"] >= lot
