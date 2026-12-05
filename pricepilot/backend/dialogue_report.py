"""A partial report can expose missing operands without substituting zero for them."""
from decimal import Decimal
from backend import dialogue_state as fields
from backend import store_dialogue as store
from backend.shop_questions import merchant_share

def conditional(inputs, limitation=""):
    prices=inputs.get("candidate_prices") or ([inputs["reference_price"]] if inputs.get("reference_price") else [])
    rate=inputs.get("fee_rate_pct")
    rates=[rate] if rate is not None else [0,5,10]
    missing_costs=[fields.LABELS[k] for k in ("unit_cost","other_variable_cost") if inputs.get(k) is None]
    known_cost=sum(Decimal(str(inputs[k])) for k in ("unit_cost","other_variable_cost") if inputs.get(k) is not None)
    scenarios=[]
    if not limitation:
        coupon=inputs.get("coupon",{})
        for price in prices:
            gross=Decimal(str(price))
            fee_base=gross-Decimal(str(coupon.get("amount",0))) if coupon.get("basis")=="net" else gross
            for r in rates:
                headroom=gross-fee_base*Decimal(str(r))/100-known_cost-Decimal(str(merchant_share(coupon)))
                suffix="".join(" − "+label for label in missing_costs)
                scenarios.append({"price":price,"fee_pct":r,"illustrative":rate is None,
                                  "expression":f"{headroom:.2f} 元"+suffix,
                                  "unit_contribution":None if missing_costs else float(headroom)})
    if limitation:
        basis=limitation
    elif missing_costs:
        basis="以下金额还要扣去"+"、".join(missing_costs)+"，实际单件贡献暂不能确定。"
    elif rate is None:
        basis="渠道费率待核实，分别按示例费率展示单件贡献。"
    elif inputs.get("min_unit_contribution") is None:
        basis="可比较各档单件贡献。最低贡献目标尚未确定，暂不指定试卖档位。"
    else:
        basis="基础试算已生成，待参数齐备后可计算具体售价。"
    return {"kind":"conditional","recommendation":{"price":None,"basis":basis},
            "simulation":{"price_floor":None,"candidate_results":[]},"sensitivity":scenarios,
            "formula":"单件贡献 = 商家结算收入 − 平台费用 − 进货成本 − 每件附加费用。固定成本另列。",
            "human_approval_required":True,"auto_execute":False,
            "evidence_notice":"表中标为示例的费率仅用于比较，不会写入商品参数。"}

def annotate(report,ledger):
    entries={k:{"label":fields.LABELS[k],"status":s["status"],"value":s["value"],"reason":s.get("reason")}
             for k,s in ledger.items() if k in fields.CORE or s["status"]!="pending" or s["asked_turn"] is not None}
    report["parameters"]=entries
    if "product" in report:
        report["product"]={k:v for k,v in report["product"].items() if k not in ledger or ledger[k]["status"]=="known"}
    report["assumptions"]=[f"{s['label']}：{fields.DEFAULTS[k][1]}（用户同意）" for k,s in entries.items() if s["status"]=="defaulted"]
    report["unresolved"]=[s["label"] for s in entries.values() if s["status"] in ("unknown","pending")]
    fixed=entries["fixed_cost_per_unit"]
    if fixed["status"] in ("known","defaulted"):
        for row in report["simulation"]["candidate_results"]:
            row["after_fixed_cost_per_unit"]=round(row["unit_contribution"]-fixed["value"],4)
        for row in report.get("sensitivity",[]):
            if row["unit_contribution"] is not None:
                row["after_fixed_cost_per_unit"]=round(row["unit_contribution"]-fixed["value"],4)
    return report

def summary(report):
    if report.get("kind")!="conditional":
        return store.summary(report)
    output=[report["recommendation"]["basis"]]
    for row in report["sensitivity"][:6]:
        label="示例抽成" if row["illustrative"] else "抽成"
        output.append(f"卖 {row['price']:g} 元，{label} {row['fee_pct']:g}%：{row['expression']}。")
    if not report["sensitivity"]:
        output.append(report["formula"])
    return "\n".join(output)
