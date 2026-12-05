"""Sun team portfolio calculation, PR #12 at 99feee17.

Source: https://github.com/sunhuizhangai-oss/price-pilot/blob/99feee17b04f838cc36634b0c325cb05f5fb9062/backend/cost_accounting.py
"""
from math import isfinite

def _nonnegative(data, key, default=0.0):
    value=float(data.get(key,default) or 0)
    if not isfinite(value) or value<0:
        raise ValueError(f"{key}必须是非负有限数")
    return value

def calculate_product_portfolio(accounting: dict, products: list[dict],
                                monthly_actual_revenue: float=0.0,
                                initial_investment: float=0.0,
                                recoverable_terminal_value: float=0.0,
                                lease_months_remaining: int|None=None) -> dict:
    """Calculate multi-SKU CVP from SKU-level economics and observed/estimated mix.

    Use monthly_revenue to derive observed revenue shares, or revenue_share
    (fractions summing to one) when the merchant has no sales history. The
    latter is explicitly labeled as a merchant estimate.
    """
    if not isinstance(products,list) or not products:
        raise ValueError("请至少录入一件商品")
    rows=[]; revenue_total=0.0; share_total=0.0
    revenue_mode=(all(x.get("monthly_revenue") is not None for x in products)
      and sum(float(x.get("monthly_revenue") or 0) for x in products)>0)
    for index,p in enumerate(products):
        name=str(p.get("name") or f"商品{index+1}").strip()
        price=float(p.get("average_selling_price",0))
        if not isfinite(price) or price<=0: raise ValueError(f"{name}的平均售价必须大于0")
        costs=p.get("unit_variable_costs") or {}
        variable=sum(_nonnegative(costs,k) for k in
          ("purchase","packaging","freight","expected_markdown_loss","expected_return_loss","other"))
        fee=float(p.get("sales_fee_rate",0))
        if not isfinite(fee) or fee<0 or fee>=1: raise ValueError(f"{name}的手续费率必须在0到1之间")
        contribution=price*(1-fee)-variable
        # Preserve negative SKU contribution: hiding loss-making products as
        # zero margin would overstate the portfolio's break-even performance.
        cmr=contribution/price
        row={"product_id":str(p.get("product_id") or index+1),"name":name,
          "average_selling_price":price,"unit_variable_cost":variable,
          "sales_fee_rate":fee,"unit_contribution":contribution,
          "contribution_margin_ratio":cmr}
        if revenue_mode:
            rev=float(p.get("monthly_revenue",0) or 0)
            if not isfinite(rev) or rev<0: raise ValueError(f"{name}月销售额不合法")
            row["monthly_revenue"]=rev
            revenue_total+=rev
        else:
            share=float(p.get("revenue_share",0))
            if not isfinite(share) or share<0: raise ValueError(f"{name}收入占比不合法")
            row["revenue_share"]=share
            share_total+=share
        rows.append(row)
    if revenue_mode:
        if revenue_total<=0: raise ValueError("各商品月销售额合计必须大于0，或改用店主估计的收入占比")
        for row in rows: row["revenue_share"]=row["monthly_revenue"]/revenue_total
        mix_basis="observed_sku_monthly_revenue"
    else:
        if abs(share_total-1.0)>0.01: raise ValueError("店主估计的各商品收入占比之和应为100%")
        mix_basis="merchant_estimated_revenue_mix"
    weighted_cmr=sum(x["revenue_share"]*x["contribution_margin_ratio"] for x in rows)
    if weighted_cmr<=0:
        return {"status":"no_positive_contribution","products":rows,
          "weighted_contribution_margin_ratio":weighted_cmr,
          "message":"当前商品组合没有正的加权贡献毛益率，无法通过增加销售额达到保本。"}
    actual=float(monthly_actual_revenue) if monthly_actual_revenue else revenue_total if revenue_mode else 0.0
    if not isfinite(actual) or actual<0: raise ValueError("整店月销售额不合法")
    cash_fixed=float(accounting["monthly_fixed_cash_cost_total"])
    economic_fixed=float(accounting["monthly_economic_fixed_cost"])
    cash_be=cash_fixed/weighted_cmr
    economic_be=economic_fixed/weighted_cmr
    result={"model":"multi_sku_financial_break_even_V1","status":"calculated",
      "products":rows,"mix_basis":mix_basis,
      "weighted_contribution_margin_ratio":weighted_cmr,
      "cash_break_even_monthly_sales":cash_be,
      "economic_break_even_monthly_sales":economic_be,
      "actual_monthly_revenue":actual,
      "cash_safety_margin":(actual-cash_be)/actual if actual>0 else None,
      "economic_safety_margin":(actual-economic_be)/actual if actual>0 else None,
      "monthly_cash_operating_surplus_estimate":actual*weighted_cmr-cash_fixed,
      "monthly_economic_surplus_estimate":actual*weighted_cmr-economic_fixed,
      "break_even_product_targets":[{"product_id":x["product_id"],"name":x["name"],
        "revenue_share":x["revenue_share"],
        "break_even_revenue_at_mix":economic_be*x["revenue_share"],
        "break_even_units_at_mix":(economic_be*x["revenue_share"]/x["average_selling_price"]
          if x["contribution_margin_ratio"]>0 else None)}
        for x in rows],
      "notice":"按输入的商品收入结构计算。若收入结构来自历史销售，属于历史组合假设；若由店主估计，结果继承主观假设。负贡献商品会完整拉低组合贡献毛益率；商品组合变化会改变盈亏平衡点。"}
    if lease_months_remaining is not None:
        if not isinstance(lease_months_remaining,int) or lease_months_remaining<=0:
            raise ValueError("剩余租期必须为正整数月")
        invest=float(initial_investment); recovery=float(recoverable_terminal_value)
        if not isfinite(invest) or not isfinite(recovery) or invest<0 or recovery<0 or recovery>invest:
            raise ValueError("初始投资或期末回收金额不合法")
        owner=float(accounting["owner_labor_opportunity_cost"])
        required=cash_fixed+owner+(invest-recovery)/lease_months_remaining
        result["investment_recovery_monthly_sales_target"]=required/weighted_cmr
        result["investment_recovery_basis"]={"initial_investment":invest,
          "terminal_recovery":recovery,"lease_months_remaining":lease_months_remaining,
          "method":"现金固定费用+老板劳动机会成本+净初始投资/剩余租期，不重复计入折旧"}
    return result
