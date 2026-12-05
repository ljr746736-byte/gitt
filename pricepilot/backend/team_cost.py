"""Reconcile a garment's pre-commission total with its itemized invoice."""
import re
from copy import deepcopy
from decimal import Decimal
from backend import field_evidence, store_dialogue

CHOICES = ("stated", "itemized", "defer")


def inspect(stated, fields):
    if stated is None:
        return None
    stated = field_evidence.number(stated, "整件变动成本")
    purchase, other = fields.get("unit_cost"), fields.get("other_variable_cost")
    itemized = None
    if purchase is not None and other is not None:
        itemized = float(Decimal(str(purchase)) + Decimal(str(other)))
    return dict(stated=stated, itemized=itemized, purchase=purchase, other=other,
                conflict=itemized is not None and itemized != stated)


def choose(current, previous, requested=None, *, allow_defer=False):
    if not current:
        return None
    same = previous and all(current[k] == previous.get(k) for k in ("stated","purchase","other"))
    if not current["conflict"]:
        choice = "stated"
    elif requested in CHOICES:
        choice = requested
    elif same and previous.get("choice") in CHOICES:
        choice = previous["choice"]
    elif allow_defer:
        choice = "defer"
    else:
        raise ValueError("两种成本不同，请选择整件总额、明细合计或暂时跳过")
    return {**current, "choice":choice}


def message_choice(text, basis):
    if not basis or not basis["conflict"]:
        return None
    # Restrict this to explicit cost decisions, never a standalone price or quantity.
    for choice, label in (("stated","整件总额|整件成本|申报总额|总额"), ("itemized","明细合计|分项合计|明细")):
        if re.search(r"(?:按|用|选|采用|改用)(?:"+label+r")(?:算|核算|计算)?",text):
            return choice
        if re.fullmatch(r"(?:成本)?(?:按|用|选)\s*"+re.escape(f'{basis[choice]:g}')+r"\s*(?:元)?(?:算)?[。！ ]*",text):
            return choice
    return None


def effective(inputs, basis):
    if basis["choice"] == "defer":
        return {**inputs, "unit_cost":None, "other_variable_cost":None}
    if basis["choice"] == "itemized":
        return {**inputs, "unit_cost":basis["purchase"],"other_variable_cost":basis["other"]}
    # Only the calculation uses a single all-in amount. Keep the invoice fields for audit.
    return {**inputs, "unit_cost":basis["stated"], "other_variable_cost":0}


def describe(basis, inputs, *, amounts=True):
    choice = basis["choice"]
    label = "整件总额" if choice=="stated" else "明细合计"
    if choice=="defer":
        lines = [f"成本待核：整件总额 {basis['stated']:g} 元，明细合计 {basis['itemized']:g} 元。"]
    else:
        lines = [f"本次按{label} {basis[choice]:g} 元/件核算（抽成前）。"]
    if amounts and inputs.get("fee_rate_pct") is not None and not inputs.get("invalid_fee"):
        prices = inputs.get("candidate_prices") or []
        for price in prices:
            alternatives = ("itemized","stated") if choice=="defer" else (choice,)
            results = []
            for variant in alternatives:
                calc = effective(inputs,{**basis,"choice":variant})
                value = store_dialogue.contribution(calc, price)
                name = ("按明细" if variant=="itemized" else "按总额") if choice=="defer" else "每件"
                results.append(f"{name}留下 {value:.2f} 元")
            lines.append(f"卖 {price:g} 元，"+"，".join(results)+"。")
    return "\n".join(lines)


def handoff(original, state):
    trace = state.get("field_evidence",{}).get("team_import",{})
    basis = trace.get("cost_basis")
    p = state["product"]
    if not original or not basis or basis["choice"] == "defer":
        raise ValueError("请先导入含整件成本的商品并核对成本后再导出")
    if p.get("fee_rate_pct") is None or "invalid_fee" in p:
        raise ValueError("请先核对渠道抽成，再向团队导出试算")
    out = deepcopy(original)
    garment = out["Product"] if "Product" in out else out["product"]
    chosen = basis[basis["choice"]]
    purchase = basis["purchase"]
    # A negative balancing charge would fabricate a rebate. Share the all-in cost alone.
    if purchase is None:
        raise ValueError("本机可按总额试算。请补采购单价后再导出，队友工作台需要该字段。")
    other = float(Decimal(str(chosen))-Decimal(str(purchase))) if purchase is not None and purchase <= chosen else None
    garment.update(stated_unit_variable_cost_yuan=chosen, other_variable_cost_per_piece_yuan=other,
                   purchase_per_piece_yuan=purchase, fee_rate_pct=p["fee_rate_pct"],
                   is_simulated=trace["is_simulated"])
    out["cost_reconciliation"] = dict(original_purchase_yuan=basis["purchase"], original_other_yuan=basis["other"],
        original_stated_yuan=basis["stated"], selected=basis["choice"], confirmed_total_yuan=chosen)
    for quote in out.get("MarketQuote",out.get("market_quotes",[])):
        quote["source_name"] = quote.get("source_name") or quote.get("source")
        quote["is_simulated"] = trace["is_simulated"] or bool(quote.get("is_simulated"))
    for sale in out.get("SalesObservation",out.get("sales_observations",[])):
        sale["is_simulated"] = trace["is_simulated"] or bool(sale.get("is_simulated"))
    # Keep historical decisions and receipts intact; recompute only hypothetical prices.
    calc = effective(p,basis)
    rate = p["fee_rate_pct"]
    from backend.store_dialogue import minimum_price
    floor = minimum_price({"unit_cost":chosen,"other_variable_cost":0,"fee_rate_pct":rate},
        Decimal(str(chosen)), 1-Decimal(str(rate))/100, Decimal(0), Decimal(0))
    garment["break_even_yuan"] = floor
    garment["current_inventory"] = p.get("quantity",trace.get("on_hand"))
    # Imported trial plans describe plain listed prices, independent of a chat coupon.
    plan_inputs = {**calc,"coupon":{}}
    plan = out.get("TrialPlan") or {}
    for key in ("reference","custom"):
        row = plan.get(key)
        if not isinstance(row,dict) or row.get("price_yuan") is None:
            continue
        price = field_evidence.number(row["price_yuan"],"试卖价",minimum=.01)
        value = store_dialogue.contribution(plan_inputs,price)
        units = row.get("assumed_units")
        if units is not None:
            units = field_evidence.number(units,"假设销量",integer=True)
        row.update(fee_yuan=float(store_dialogue.settlement_fee(price,{},rate)),
                   contribution_per_piece_yuan=float(value), meets_break_even=price>=floor,
                   assumed_zero_fee=False,assumed_zero_extra=False,
                   hypothetical_total_contribution_yuan=None if units is None else float(value*units))
    market = out.get("market_reference")
    if isinstance(market,dict) and market.get("market_price_yuan") is not None:
        market["raised_to_break_even"] = floor > field_evidence.number(market["market_price_yuan"],"市场参考价")
    scenario = out.get("competition_scenario")
    if isinstance(scenario,dict):
        out["competition_scenario"]={k:scenario[k] for k in
            ("model","currency","amount_unit","unit","product","assumptions","offers","evidence","demo") if k in scenario}
        out["competition_scenario"]["stock"]=garment["current_inventory"]
        out["competition_scenario"]["stock_source"]="店主盘点" if garment["current_inventory"] is not None else "库存未知"
    return out
