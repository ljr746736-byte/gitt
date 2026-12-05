"""Explicit-assumption multi-scenario price simulation for clothing retail."""
from __future__ import annotations
from backend.pricing_engine import (
    CostStructure, DemandScenario, PriceConstraints, derive_price_floor,
    evaluate_price,
)


def simulate_price_scenarios(payload: dict) -> dict:
    name = str(payload.get("product_name", "商品")).strip()[:120] or "商品"
    try:
        unit_cost = float(payload["unit_cost"])
        other = float(payload.get("other_variable_cost", 0))
        fee_pct = float(payload.get("fee_rate_pct", 0))
        fixed = float(payload.get("fixed_period_cost", 0))
        reference_price = float(payload["reference_price"])
        inventory_raw = payload.get("inventory_units")
        inventory = None if inventory_raw in (None, "") else int(inventory_raw)
    except (KeyError, TypeError, ValueError):
        raise ValueError("请提供有效的单位成本、参考售价和需求情景参数")
    if unit_cost < 0 or other < 0 or fixed < 0 or not 0 <= fee_pct < 100:
        raise ValueError("成本或费率不合法")
    if reference_price <= 0 or (inventory is not None and inventory < 0):
        raise ValueError("参考售价必须大于0，库存不能小于0")
    candidates = payload.get("candidate_prices") or []
    if not isinstance(candidates, list) or not 2 <= len(candidates) <= 20:
        raise ValueError("请提供2—20个候选售价")
    candidates = sorted(set(round(float(p), 2) for p in candidates))
    if any(p <= 0 for p in candidates):
        raise ValueError("候选售价必须大于0")
    scenarios_in = payload.get("scenarios") or []
    if not 2 <= len(scenarios_in) <= 5:
        raise ValueError("请提供2—5个需求情景")
    costs = CostStructure(
        unit_cogs=unit_cost,
        other_variable_cost_per_unit=other,
        percentage_fee_rate=fee_pct / 100,
        fixed_period_cost=fixed,
        unsold_unit_loss=float(payload.get("unsold_unit_loss", 0)),
    )
    floor = derive_price_floor(costs, PriceConstraints(
        min_unit_contribution=float(payload.get("min_unit_contribution", 0))
    ))
    scenarios = []
    for item in scenarios_in:
        label = str(item.get("name", "")).strip()
        units = float(item.get("reference_units", -1))
        elasticity = float(item.get("elasticity", 1))
        if not label or units < 0 or elasticity > 0:
            raise ValueError("每个情景必须有名称、非负参考销量和小于或等于0的价格弹性")
        scenarios.append(DemandScenario(
            name=label,
            reference_price=reference_price,
            reference_units=units,
            elasticity=elasticity,
            evidence_label=str(item.get("evidence_label", "user_assumption")),
            notes=str(item.get("notes", ""))[:300],
        ))
    rows = []
    for price in candidates:
        if price < floor - 1e-9:
            rows.append({"price": price, "feasible": False,
                         "reason": f"低于成本/贡献约束价格底线 {floor:.2f} 元"})
            continue
        detail = [evaluate_price(price, costs, scenario, inventory) for scenario in scenarios]
        rows.append({
            "price": price,
            "feasible": True,
            "scenarios": [{
                "name": d["scenario"],
                "evidence_label": d["evidence_label"],
                "demand_model": d["demand_model"],
                "expected_demand": d["expected_demand"],
                "expected_sales": d["expected_sales"],
                "expected_unsold": d["expected_unsold"],
                "stockout_probability": d["stockout_probability"],
                "revenue": d["gross_revenue"],
                "unit_contribution": d["unit_contribution"],
                "contribution_profit": d["expected_contribution_profit"],
                "contribution_margin_pct": d["contribution_margin_pct"],
            } for d in detail],
        })
    return {
        "product_name": name,
        "reference_price": reference_price,
        "price_floor": floor,
        "inventory_units": inventory,
        "candidate_results": rows,
        "method": "constant_elasticity_demand_with_poisson_inventory_censoring",
        "assumptions": [
            "每个情景的参考销量和价格弹性均由用户提供；若标记为 user_assumption 或 simulated，结果只是情景模拟。",
            "模型使用恒定价格弹性需求曲线和 Poisson 需求/库存截断假设。",
            "模拟不是经过真实数据校准的销量预测，也不解决价格内生性。",
            "期间贡献利润扣除了输入的期间固定成本，但不自动等于会计净利润。",
            "候选售价只在输入集合内比较，不代表全局最优价格。",
        ],
        "human_approval_required": True,
        "auto_execute": False,
    }
