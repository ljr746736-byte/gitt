"""Clothing retail decision layer for PricePilot V0.2.

This module deliberately separates verified product facts, market observations,
and stated-preference survey evidence. It does not invent WTP or demand elasticity.
"""
from __future__ import annotations
from dataclasses import dataclass
from typing import Any
from backend.pricing_engine import CostStructure, PriceConstraints, derive_price_floor, unit_economics


def _money(value: Any, field: str, allow_zero: bool = True) -> float:
    try:
        x = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{field} 必须是数字")
    if x < 0 or (not allow_zero and x <= 0):
        raise ValueError(f"{field} 数值不合法")
    return x


def validate_product(product: dict) -> dict:
    name = str(product.get("name", "")).strip()
    if not name:
        raise ValueError("请告诉我商品名称")
    attrs = product.get("attributes") or {}
    if not isinstance(attrs, dict):
        raise ValueError("商品属性必须是对象")
    return {
        "name": name[:120],
        "category": str(product.get("category", "服装"))[:40],
        "brand": str(product.get("brand", "")).strip()[:100],
        "style_code": str(product.get("style_code", "")).strip()[:100],
        "supplier": str(product.get("supplier", "")).strip()[:120],
        "attributes": {str(k)[:60]: str(v)[:300] for k, v in attrs.items()},
        "verified_fields": list(product.get("verified_fields") or []),
        "unknown_fields": list(product.get("unknown_fields") or []),
    }


def analyze_quotes(quotes: list[dict], currency: str = "CNY") -> dict:
    clean = []
    for q in quotes or []:
        price = _money(q.get("price"), "市场报价", allow_zero=False)
        match = q.get("match_type", "unverified")
        if match not in {"exact", "similar", "unverified"}:
            raise ValueError("报价匹配类型必须是 exact、similar 或 unverified")
        clean.append({
            "title": str(q.get("title", ""))[:200],
            "source": str(q.get("source", ""))[:120],
            "url": str(q.get("url", ""))[:1000],
            "price": round(price, 2),
            "currency": str(q.get("currency", currency)),
            "match_type": match,
            "differences": str(q.get("differences", ""))[:500],
            "observed_at": str(q.get("observed_at", ""))[:80],
            "price_type": str(q.get("price_type", "listed")),
        })
    exact = [q["price"] for q in clean if q["match_type"] == "exact" and q["currency"] == currency]
    similar = [q["price"] for q in clean if q["match_type"] == "similar" and q["currency"] == currency]
    def stats(values):
        if not values:
            return None
        s = sorted(values)
        mid = len(s)//2
        median = s[mid] if len(s)%2 else (s[mid-1]+s[mid])/2
        return {"count":len(s),"min":s[0],"median":round(median,2),"max":s[-1]}
    return {"quotes":clean,"exact_stats":stats(exact),"similar_stats":stats(similar),
            "warning":"同款和相似款分开统计；挂牌价不等于成交价。未核实报价不得作为同款价格。", "currency":currency}


def analyze_price_ladder(product: dict, tiers: list[dict], survey: list[dict] | None = None,
                         fee_rate_pct: float = 0, fixed_cost_period: float = 0,
                         target_exposure: float | None = None, objective: str = "balanced") -> dict:
    product = validate_product(product)
    fee = _money(fee_rate_pct, "费率") / 100
    fixed = _money(fixed_cost_period, "期间固定成本")
    if not 2 <= len(tiers) <= 6:
        raise ValueError("请设置2—6个有真实差异的商品/服务价格层级")
    rows=[]
    for idx,t in enumerate(tiers):
        label=str(t.get("label", f"方案{idx+1}")).strip()
        price=_money(t.get("price"), f"{label}售价", allow_zero=False)
        cost=_money(t.get("unit_cost"), f"{label}单位成本")
        other=_money(t.get("other_cost",0), f"{label}其他变动成本")
        attrs=str(t.get("differences","")).strip()
        if not attrs:
            raise ValueError(f"{label}必须说明与其他价格层级的真实商品或服务差异")
        costs=CostStructure(unit_cogs=cost,other_variable_cost_per_unit=other,
                            percentage_fee_rate=fee,fixed_period_cost=fixed)
        econ=unit_economics(price,costs)
        floor=derive_price_floor(costs,PriceConstraints())
        rows.append({"tier_id":str(t.get("tier_id",idx+1)),"label":label,"price":round(price,2),
                     "unit_cost":round(cost,2),"other_variable_cost":round(other,2),
                     "differences":attrs,"unit_contribution":econ["unit_contribution"],
                     "contribution_margin_pct":econ["contribution_margin_pct"],
                     "gross_margin_pct":econ["gross_margin_pct"],"price_floor":floor,
                     "above_cost_floor":price>=floor})
    # Survey is aggregate, anonymous stated-preference evidence by tier and price.
    survey_rows=[]
    for s in survey or []:
        tier_id=str(s.get("tier_id",""))
        n=int(_money(s.get("respondents"),"问卷人数",allow_zero=False))
        yes=int(_money(s.get("purchase_intent"),"表示愿意购买人数"))
        if yes>n:
            raise ValueError("表示愿意购买人数不能超过问卷人数")
        survey_rows.append({"tier_id":tier_id,"respondents":n,"purchase_intent":yes,
                            "stated_intent_rate":round(yes/n,4),
                            "method":str(s.get("method","Gabor-Granger stated preference"))})
    for row in rows:
        matched=[s for s in survey_rows if s["tier_id"]==row["tier_id"]]
        row["stated_intent_rate"]=None
        row["estimated_stated_intenders"]=None
        if matched:
            n=sum(x["respondents"] for x in matched)
            yes=sum(x["purchase_intent"] for x in matched)
            row["stated_intent_rate"]=round(yes/n,4)
            if target_exposure is not None:
                row["estimated_stated_intenders"]=round(float(target_exposure)*yes/n,2)
    # Pareto frontier: higher unit contribution and stated intent are desirable.
    frontier=[]
    for a in rows:
        dominated=False
        for b in rows:
            if a is b: continue
            intent_a=a["stated_intent_rate"]
            intent_b=b["stated_intent_rate"]
            # Only compare intent when both tiers have survey evidence.
            intent_ge=(intent_b is None or intent_a is None or intent_b>=intent_a)
            intent_gt=(intent_b is not None and intent_a is not None and intent_b>intent_a)
            profit_ge=b["unit_contribution"]>=a["unit_contribution"]
            profit_gt=b["unit_contribution"]>a["unit_contribution"]
            if profit_ge and intent_ge and (profit_gt or intent_gt):
                dominated=True; break
        if not dominated: frontier.append(a["tier_id"])
    if objective not in {"profit","intent","balanced"}:
        raise ValueError("经营目标无效")
    eligible=[r for r in rows if r["above_cost_floor"]]
    if objective=="intent":
        ranked=[r for r in eligible if r["stated_intent_rate"] is not None]
        recommendation=max(ranked,key=lambda r:r["stated_intent_rate"])["tier_id"] if ranked else None
        reason="按匿名调查中的陈述购买意愿排序；没有调查数据时不推荐具体层级。"
    elif objective=="profit":
        recommendation=max(eligible,key=lambda r:r["unit_contribution"])["tier_id"] if eligible else None
        reason="按单位贡献利润排序，不代表期间总利润或净利润最优。"
    else:
        recommendation=None
        reason="展示Pareto非劣方案，不强行合成为一个价格；由商家根据目标选择。"
    return {"product":product,"tiers":rows,"survey":survey_rows,"pareto_tier_ids":frontier,
            "objective":objective,"recommended_tier_id":recommendation,"decision_reason":reason,
            "target_exposure":target_exposure,
            "limitations":["调查中的购买意愿是陈述偏好，不等于真实购买率。",
                           "没有真实成交数据时，不推断真实价格弹性。",
                           "没有库存和销量数据时，不计算期间利润或库存风险。",
                           "商品差异必须有可核验属性或真实服务支撑。",
                           "同款与相似款报价不得混为一组。"],
            "human_approval_required":True,"auto_execute":False}
