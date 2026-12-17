"""Additional history-only benchmark arms (docs/track_a_protocol.md, deviation 13). No LLM calls.

B1 TSB fill-rate (r,Q): lead-time-demand sample rescaled to the Teunter-Syntetos-Babai (2011) demand rate.
B2 Bootstrap fill-rate (r,Q): Markov-chain bootstrap of lead-time demand (Willemain, Smart and Schwarz, 2004; sizes resampled without jitter).
B3 MOQ-aware order-up-to: s = S - M (one parameter S), the smallest S whose replay over the search window reaches the target fill.

B1 and B2 reuse the A1 fill-rate approximation and the A1 order quantity rule; only the lead-time-demand distribution changes.
"""

from __future__ import annotations

import math
import zlib
from typing import Any, Callable

import numpy as np

from . import core, trackA

TSB_ALPHA = 0.1
TSB_BETA = 0.1
BOOT_PATHS = 2000


def tsb_rate(wd: np.ndarray, alpha: float = TSB_ALPHA, beta: float = TSB_BETA) -> float:
    """Teunter-Syntetos-Babai demand rate per working day: probability of demand (updated every period) times mean size."""
    if wd.size == 0 or not np.any(wd > 0):
        return 0.0
    first = int(np.argmax(wd > 0))
    p = float(np.mean(wd > 0))
    z = float(wd[first])
    for d in wd:
        if d > 0:
            p += alpha * (1.0 - p)
            z += beta * (d - z)
        else:
            p += alpha * (0.0 - p)
    return p * z


def _qty_for_rate(it: trackA.Item, rate: float) -> int:
    q = core._order_quantity({**it.stats, "mean_daily_demand": rate})
    if it.lot:
        q = it.lot * math.ceil(q / it.lot)
        return it.lot * max(1, it.cap // it.lot) if it.cap and q > it.cap else q
    return min(q, it.cap) if it.cap else q


def _rop_from_samples(samples: np.ndarray, beta: float, q: int) -> int:
    def n_of(x: float) -> float:
        return float(np.mean(np.maximum(samples - x, 0.0)))

    def fill(r: int) -> float:
        return 1.0 - (n_of(r) - n_of(r + q)) / q

    lo, hi = 0, int(math.ceil(samples.max())) + 1
    if fill(hi) < beta:
        return hi
    while lo < hi:
        mid = (lo + hi) // 2
        if fill(mid) >= beta:
            hi = mid
        else:
            lo = mid + 1
    return lo


def b1_tsb_rq(it: trackA.Item, beta: float) -> dict[str, Any]:
    rate = tsb_rate(it.wd_hist)
    base = trackA.ltd_samples(it)
    mean_hist = float(it.wd_hist.mean()) if it.wd_hist.size else 0.0
    samples = base * (rate / mean_hist) if mean_hist > 0 else base
    q = _qty_for_rate(it, rate if rate > 0 else it.stats["mean_daily_demand"])
    return {"rop": _rop_from_samples(samples, beta, q), "oq": q, "out_to": None}


def bootstrap_ltd(it: trackA.Item, paths: int = BOOT_PATHS) -> np.ndarray:
    """Two-state (zero / non-zero) Markov bootstrap of lam-day demand; non-zero sizes resampled from the history."""
    wd, lam = it.wd_hist, it.lam
    nz = wd[wd > 0]
    if wd.size < 2 or nz.size == 0:
        return np.zeros(1)
    rng = np.random.default_rng(zlib.crc32(it.key.encode("utf-8")))
    state = (wd > 0).astype(int)
    prev, nxt = state[:-1], state[1:]
    p_nz = [float(np.mean(nxt[prev == s])) if np.any(prev == s) else float(np.mean(state)) for s in (0, 1)]
    cur = np.full(paths, state[-1])
    total = np.zeros(paths)
    for _ in range(lam):
        cur = (rng.random(paths) < np.where(cur == 1, p_nz[1], p_nz[0])).astype(int)
        total += cur * rng.choice(nz, size=paths)
    return total


def b2_bootstrap_rq(it: trackA.Item, beta: float) -> dict[str, Any]:
    q = trackA._qty(it)
    return {"rop": _rop_from_samples(bootstrap_ltd(it), beta, q), "oq": q, "out_to": None}


def b3_moq_base_stock(it: trackA.Item, beta: float) -> dict[str, Any]:
    """Order up to S whenever the position is at most S - M (every release is at least M); S by bisection on the search window."""
    def run(S: int) -> dict[str, float]:
        return trackA.replay_window(it, S - it.moq, it.moq, S)

    lo = it.moq
    hi = max(it.moq + 1, int(trackA.SEARCH_BOX * (trackA.a1_fill_rate_rq(it, beta)["rop"] + trackA._qty(it))))
    if it.cap:
        hi = min(hi, it.cap)
    lo = min(lo, hi)
    if run(hi)["fill"] < beta:
        S = hi
    else:
        while lo < hi:
            mid = (lo + hi) // 2
            if run(mid)["fill"] >= beta:
                hi = mid
            else:
                lo = mid + 1
        S = lo
    return {"rop": max(0, S - it.moq), "oq": it.moq, "out_to": S}


EXTRA_ARMS: dict[str, Callable[[trackA.Item, float], dict[str, Any]]] = {
    "B1_tsb_rq": b1_tsb_rq,
    "B2_bootstrap_rq": b2_bootstrap_rq,
    "B3_moq_base_stock": b3_moq_base_stock,
}
