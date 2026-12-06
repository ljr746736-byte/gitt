"""Descriptive price-elasticity estimates from Li Shuhe's comparable trial-period study.

This consumes the demand_learning summary produced by web/demand.js. It keeps
store/period/SKU groups separate and never pools unlike periods. The result is
an observational trial association, not a randomized causal effect.
"""
from __future__ import annotations
from math import log, isfinite

def estimate_trial_learning_elasticity(study: dict | None) -> dict:
    if not isinstance(study,dict):
        return {"status":"no_trial_learning","groups":[],"message":"商品没有可用的可比试卖学习记录。"}
    groups_out=[]
    for group in study.get("groups") or []:
        valid=[]
        excluded={"too_few_periods":0,"invalid":0,"zero_mean_sales":0}
        for level in group.get("levels") or []:
            try:
                p=float(level.get("price"))
                n=int(level.get("n",0))
                q=float(level.get("meanUnits"))
                if not isfinite(p) or p<=0 or n<2:
                    excluded["too_few_periods" if n<2 else "invalid"]+=1
                    continue
                if not isfinite(q) or q<0:
                    excluded["invalid"]+=1; continue
                if q==0:
                    excluded["zero_mean_sales"]+=1; continue
                valid.append({"price":p,"periods":n,"mean_units":q,
                  "from":level.get("from"),"to":level.get("to")})
            except (TypeError,ValueError):
                excluded["invalid"]+=1
        valid.sort(key=lambda x:x["price"])
        if len(valid)<2:
            groups_out.append({"store":group.get("store"),"period_group":group.get("label"),
              "sku":group.get("sku"),"status":"insufficient_price_levels",
              "n_price_levels":len(valid),"levels":valid,"excluded":excluded,
              "elasticity":None,
              "message":"至少需要两个不同售价，且每个售价至少有两个完整、可比的销售时段。"})
            continue
        xs=[log(x["price"]) for x in valid]
        ys=[log(x["mean_units"]) for x in valid]
        ws=[float(x["periods"]) for x in valid]
        xbar=sum(w*x for w,x in zip(ws,xs))/sum(ws)
        ybar=sum(w*y for w,y in zip(ws,ys))/sum(ws)
        denom=sum(w*(x-xbar)**2 for w,x in zip(ws,xs))
        if denom<=1e-12:
            elasticity=None; status="not_identified"
        else:
            elasticity=sum(w*(x-xbar)*(y-ybar) for w,x,y in zip(ws,xs,ys))/denom
            status="estimated_trial_association"
        groups_out.append({"store":group.get("store"),"period_group":group.get("label"),
          "sku":group.get("sku"),"status":status,"elasticity":elasticity,
          "n_price_levels":len(valid),"total_period_observations":sum(ws),
          "levels":valid,"excluded":excluded,
          "reference_level":max(valid,key=lambda x:(x.get("to") or "",x["periods"])),
          "uncertainty_status":"not_estimated_from_aggregated_export",
          "evidence_label":"observed_trial_period_association",
          "causal_warning":"这是同店同组可比试卖时段的观察性价格—销量关联；若价格安排与日期、客流、促销或天气同时变化，不能解释为纯因果价格弹性。"})
    available=[g for g in groups_out if g.get("elasticity") is not None]
    return {"model":"merchant_trial_period_log_log_V1",
      "status":"estimated" if available else "insufficient_data",
      "groups":groups_out,"n_groups":len(groups_out),"n_estimable_groups":len(available),
      "pooling":"不同门店、试卖时段和SKU组不自动合并；需要先确认可比性。",
      "notice":"只使用李书赫 demand_learning 中已筛选的完整供货、可比销售时段；聚合导出没有足够信息计算可靠标准误或因果区间。零销量价格层单独计数，不能直接取对数。"}


def forecast_trial_price_scenarios(study: dict | None, unit_variable_cost: float,
                                   fee_rate: float, candidate_prices: list[float],
                                   inventory: float | None=None) -> dict:
    """Forecast one-SKU scenarios from observed comparable trial-period elasticity.

    The recommendation is restricted to the observed price range. Forecasts
    outside that range are marked extrapolations and cannot win the MVP choice.
    """
    if not isfinite(float(unit_variable_cost)) or unit_variable_cost<0:
        raise ValueError("单位变动成本不合法")
    if not isfinite(float(fee_rate)) or not 0<=fee_rate<1:
        raise ValueError("手续费率必须在0到1之间")
    prices=sorted({float(p) for p in candidate_prices if isfinite(float(p)) and float(p)>0})
    if not prices: raise ValueError("至少需要一个有效候选价格")
    if inventory is not None and (not isfinite(float(inventory)) or inventory<0):
        raise ValueError("库存不能为负数")
    estimated=estimate_trial_learning_elasticity(study)
    price_scale=100.0 if isinstance(study,dict) and study.get("money_unit")=="fen" else 1.0
    results=[]
    for group in estimated["groups"]:
        elasticity=group.get("elasticity")
        ref=group.get("reference_level")
        if elasticity is None or not ref:
            results.append({**group,"candidate_scenarios":[],"recommended_price":None})
            continue
        observed=[x["price"]/price_scale for x in group["levels"]]
        lo,hi=min(observed),max(observed)
        reference_price=float(ref["price"])/price_scale
        scenarios=[]
        for price in prices:
            demand=float(ref["mean_units"])*(price/reference_price)**float(elasticity)
            sales=min(demand,float(inventory)) if inventory is not None else demand
            contribution_per_unit=price*(1-fee_rate)-unit_variable_cost
            in_range=lo<=price<=hi
            scenarios.append({"price":price,"expected_demand_per_comparable_period":demand,
              "expected_sales":sales,"expected_ending_inventory":max(0,float(inventory)-sales) if inventory is not None else None,
              "reference_price":reference_price,"contribution_per_unit":contribution_per_unit,
              "expected_contribution_per_comparable_period":contribution_per_unit*sales,
              "within_observed_price_range":in_range,"extrapolation":not in_range,
              "feasible":contribution_per_unit>=0})
        eligible=[x for x in scenarios if x["within_observed_price_range"] and x["feasible"]]
        winner=max(eligible,key=lambda x:x["expected_contribution_per_comparable_period"]) if eligible else None
        results.append({**group,"candidate_scenarios":scenarios,
          "recommended_price":winner["price"] if winner else None,
          "recommendation_basis":"observed_trial_elasticity_within_price_range" if winner else "no_feasible_in_range_candidate"})
    return {"model":"observed_trial_elasticity_price_scenarios_V1",
      "status":"estimated" if any(g.get("elasticity") is not None for g in results) else "insufficient_data",
      "groups":results,"unit_variable_cost":unit_variable_cost,"fee_rate":fee_rate,
      "input_money_unit":study.get("money_unit","yuan") if isinstance(study,dict) else "unknown",
      "scenario_money_unit":"yuan",
      "inventory":inventory,"recommendation_policy":"仅在已观察价格区间内、且贡献为正的候选价格中选择；区间外结果只展示为外推，不用于推荐。",
      "limitations":["这是可比试卖时段的观察性价格—销量关系，不是随机实验因果效应。",
        "聚合数据没有足够信息计算标准误或置信区间。",
        "不同门店/时段/SKU分组不自动合并；每组推荐分别呈现。",
        "单商品试卖弹性不能直接识别竞品涨价带来的交叉替代弹性。"]}
