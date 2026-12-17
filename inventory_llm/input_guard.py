"""Check that an agent's reported data summary matches the input rows it was given. No LLM calls."""

from __future__ import annotations

from inventory_llm import core

MEAN_TOLERANCE = 0.20


def expected(rows: list[dict]) -> dict:
    working = [abs(core.f(r.get("actual_demand"), 0.0)) for r in rows if core.is_working_day(r)]
    return {"total_rows": len(rows), "working_days": len(working),
            "mean_demand": sum(working) / len(working) if working else 0.0}


def problems(artifact: dict, rows: list[dict]) -> list[str]:
    exp = expected(rows)
    dq = artifact.get("data_quality") or {}
    out = []
    if dq.get("total_rows") != exp["total_rows"]:
        out.append(f"total_rows {dq.get('total_rows')} != input {exp['total_rows']}")
    if dq.get("working_days") != exp["working_days"]:
        out.append(f"working_days {dq.get('working_days')} != input {exp['working_days']}")
    mean = (artifact.get("demand_analysis") or {}).get("mean_daily_demand")
    if not isinstance(mean, (int, float)):
        out.append("mean_daily_demand missing")
    elif exp["mean_demand"] and abs(mean / exp["mean_demand"] - 1) > MEAN_TOLERANCE:
        out.append(f"mean_daily_demand {mean:.1f} differs >{MEAN_TOLERANCE:.0%} from input {exp['mean_demand']:.1f}")
    return out
