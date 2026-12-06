"""Adapt reconciled team SalesObservation records to Sun's per-period demand estimator."""
from collections import defaultdict
from datetime import date
from math import isfinite
from statistics import mean

from backend.merchant_demand_learning import estimate_trial_learning_elasticity
from backend.pricing_engine.engine import constant_elasticity_demand


def period_fields(row, normalized):
    period = row.get("trial_period")
    if not isinstance(period, dict) or normalized["reason"]:
        return {}
    try:
        day = date.fromisoformat(normalized["date"]).isoformat()
    except ValueError:
        return {}
    store = row.get("store")
    label = period.get("group")
    if not all(isinstance(k, str) and 0 < len(k.strip()) <= 120 for k in (store, label)):
        return {}
    # Keep the identity even on ineligible records to catch overlapping summaries.
    clean = (period.get("availability") == "full" and period.get("listed_price_yuan") == normalized["price"]
             and normalized["price"] > 0 and row.get("discount_total_yuan") == 0
             and row.get("refund_total_yuan") == 0 and period.get("wasted_units") == 0)
    return {"store": store.strip(), "period": label.strip(), "day": day, "usable": clean}


def grouped_periods(evidence):
    by_day = defaultdict(list)
    for sale in evidence.get("imported_retail", {}).get("sales", []):
        period = sale.get("trial_period")
        if period:
            by_day[(period["store"], period["period"], period["day"])].append(sale)
    by_group = defaultdict(lambda: defaultdict(list))
    for (store, label, day), records in by_day.items():
        if len(records) == 1 and records[0]["trial_period"]["usable"]:
            record = records[0]
            by_group[(store, label)][record["price"]].append((day, record["units"]))
    groups = []
    for (store, label), prices in sorted(by_group.items()):
        levels = []
        for price, records in sorted(prices.items()):
            levels.append(dict(price=price, n=len(records), meanUnits=mean(r[1] for r in records),
                               **{"from": min(records)[0], "to": max(records)[0]}))
        groups.append(dict(store=store, label=label, levels=levels))
    return groups


def compare_periods(groups, rows, stock, goal):
    """Prefer measured levels (including zero sales). Interpolate only within nearby tested levels."""
    comparisons = []
    for group in groups:
        levels = {r["price"]: r for r in group["levels"] if r["n"] >= 2}
        if len(levels) < 2:
            continue
        scenarios = []
        for base in rows:
            price = base["price"]
            row = dict(base, exposure=group["store"] + " · " + group["label"])
            scenarios.append(row)
            if price in levels:
                anchor = levels[price]
                demand = anchor["meanUnits"]
                row.update(basis="完整时段实卖均值", periods=anchor["n"], dates=[anchor["from"], anchor["to"]])
            else:
                left = max((p for p in levels if p < price), default=None)
                right = min((p for p in levels if p > price), default=None)
                if left is None or right is None:
                    row["basis"] = "超出实卖价格范围"
                    continue
                if not 0 < levels[right]["meanUnits"] <= levels[left]["meanUnits"]:
                    row["basis"] = "相邻记录不足以估算"
                    continue
                fitted = estimate_trial_learning_elasticity({"groups":[{**group, "levels":[levels[left],levels[right]]}]})
                slope = fitted["groups"][0]["elasticity"]
                if slope is None or not isfinite(slope):
                    row["basis"] = "相邻记录不足以估算"
                    continue
                demand = constant_elasticity_demand(price, left, levels[left]["meanUnits"], min(0.0, slope))
                row.update(basis="按两档时段实卖内插", anchors=[left,right], elasticity=round(slope,4),
                           periods=levels[left]["n"] + levels[right]["n"],
                           dates=[min(levels[left]["from"],levels[right]["from"]),
                                  max(levels[left]["to"],levels[right]["to"])])
            sold = min(stock, demand) if stock is not None else demand
            row.update(units=round(sold,2), contribution=round(sold * row["unit"],2),
                       remaining=round(stock-sold,2) if stock is not None else None)
        supported = [r for r in scenarios if r["eligible"] and r.get("units") is not None]
        metric = "units" if goal == "销量" else "contribution"
        winner = None
        if len(supported) >= 2:
            top = max(r[metric] for r in supported)
            best = [r for r in supported if r[metric] == top and r["units"] > 0]
            if len(best) == 1:
                winner = best[0]["price"]
        comparisons.append(dict(label=group["store"]+" · "+group["label"], rows=scenarios, trial_price=winner))
    return comparisons
