"""Synthetic testbed runner (no LLM): .venv/bin/python scripts/run_trackA_synthetic.py [--reps 30]"""

from __future__ import annotations

import argparse
import itertools
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from inventory_llm.trackA_synthetic import Setting, run_setting  # noqa: E402

DEMAND = {"lumpy (p=0.1, m=20)": (0.1, 20.0), "intermittent (p=0.4, m=6)": (0.4, 6.0), "smooth (p=0.9, m=4)": (0.9, 4.0)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reps", type=int, default=30)
    ap.add_argument("--out", default=str(ROOT / "outputs" / "trackA" / "synthetic"))
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    results = []
    for i, ((label, (p, m)), moq_mult, cap_mult) in enumerate(itertools.product(DEMAND.items(), (0.0, 1.5), (0.0, 1.2))):
        res = run_setting(Setting(p=p, m=m, lam=5, moq_mult=moq_mult, cap_mult=cap_mult), reps=args.reps, seed=100 + i)
        res["label"] = label
        results.append(res)
        a = res["arms"]
        print(f"{label:28s} MOQ x{moq_mult:<3} cap x{cap_mult:<3} gap% A1 {a['A1@0.95']['mean_gap_pct']:6.1f} A3 {a['A3@0.95']['mean_gap_pct']:6.1f} A4 {a['A4@0.95']['mean_gap_pct']:6.1f}"
              f"  fill A1 {100 * a['A1@0.95']['mean_fill']:.1f}")
    (out / "synthetic_report.json").write_text(json.dumps({"reps": args.reps, "results": results,
        "note": "gap = cost / cost of lower envelope of constant-(r,Q) grid on a 20000-day path, at equal out-of-sample fill"}, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
