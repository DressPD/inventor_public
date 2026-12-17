"""Tests for the extra history-only arms (TSB, Markov bootstrap, MOQ-aware order-up-to)."""

from __future__ import annotations

import numpy as np
import pytest

from inventory_llm import trackA, trackA_extra
from tests.test_trackA import _item


def test_tsb_rate_constant_demand():
    assert trackA_extra.tsb_rate(np.full(200, 3.0)) == pytest.approx(3.0)


def test_tsb_rate_zero_history():
    assert trackA_extra.tsb_rate(np.zeros(50)) == 0.0


def test_tsb_rate_decays_after_demand_stops():
    wd = np.concatenate([np.full(100, 2.0), np.zeros(100)])
    assert trackA_extra.tsb_rate(wd) < 0.01 * trackA_extra.tsb_rate(wd[:100])


def test_bootstrap_reproducible_and_non_negative():
    rng = np.random.default_rng(1)
    it = _item(list(rng.poisson(0.5, 300).astype(float)))
    a, b = trackA_extra.bootstrap_ltd(it, 500), trackA_extra.bootstrap_ltd(it, 500)
    assert np.array_equal(a, b) and a.min() >= 0
    assert set(np.unique(a)) <= {float(x) for x in np.arange(0, 3 * max(it.wd_hist) + 1)}


def test_bootstrap_all_zero_history():
    it = _item([0.0] * 100)
    assert trackA_extra.bootstrap_ltd(it).max() == 0


def test_fill_rate_arms_monotone_in_target():
    rng = np.random.default_rng(2)
    it = _item(list(rng.poisson(1.5, 400).astype(float)))
    for arm in (trackA_extra.b1_tsb_rq, trackA_extra.b2_bootstrap_rq):
        rops = [arm(it, b)["rop"] for b in trackA.BETAS]
        assert rops == sorted(rops) and rops[-1] >= rops[0]


@pytest.mark.parametrize("moq,cap", [(5, 0), (8, 60)])
def test_moq_base_stock_structure(moq, cap):
    rng = np.random.default_rng(3)
    it = _item(list(rng.poisson(2.0, 400).astype(float)), moq=moq, cap=cap)
    p = trackA_extra.b3_moq_base_stock(it, 0.95)
    assert p["oq"] == moq and p["rop"] == p["out_to"] - moq and p["rop"] >= 0
    if cap:
        assert p["out_to"] <= cap
    res = trackA.replay_test(it, p["rop"], p["oq"], p["out_to"])
    assert res["min_release"] == 0 or res["min_release"] >= moq


def test_extra_arms_registry():
    assert set(trackA_extra.EXTRA_ARMS) == {"B1_tsb_rq", "B2_bootstrap_rq", "B3_moq_base_stock"}
