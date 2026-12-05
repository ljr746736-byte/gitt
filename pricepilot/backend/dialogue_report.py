"""A partial report can expose missing operands without substituting zero for them."""
from decimal import Decimal
import re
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
                                  "headroom":float(headroom), "expression":f"{headroom:.2f} 元"+suffix,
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

def follow_up_style(text, focus):
    if re.search(r"一句话|简单(?:点|说)|说人话|直接说|只说结论|听不懂|看不懂",text):
        return "brief"
    if re.search(r"(?:怎么|怎样|如何)(?:做.{0,3})?(?:试价|试卖|测价|试一试|验证)|(?:具体|那要|我该|我该要)怎么试|怎么知道.{0,10}(?:愿意买|有人买)",text):
        return "experiment"
    if re.search(r"还能花多少|最多.{0,10}(?:运费|费用|抽成)|(?:运费|费用|抽成).{0,7}(?:上限|最多|超过多少)|(?:是|算)净赚|(?:是|算)净利", text):
        return "fee_limit"
    if re.search(r"为什么|为啥|凭什么|咋算|怎么算出来|怎么得出",text):
        return "explain"
    return focus if focus in ("brief","explain","experiment","fee_limit") else "price"

def experiment(prices):
    amounts=" 和 ".join(f"{p:g} 元" for p in (min(prices),max(prices))) if len(set(prices))>1 else ""
    return (f"把同一件商品放在相近的两个时段，轮流报{amounts or '两个候选价'}，陈列和优惠保持一样。"
            "每档记下看到报价的人数、实际付款的件数和退款。"
            "费用核清后，用每档留下的总金额除以看到报价的人数，再决定保留哪档。")

def conditional_advice(report, inputs, style):
    rows=report.get("sensitivity",[])
    if not rows:
        return report["recommendation"]["basis"]+" "+report["formula"]
    # A zero-fee scenario is the ceiling before an unknown nonnegative fee, never a default.
    amounts={r["price"]:r["headroom"] for r in rows
             if "headroom" in r and (not r["illustrative"] or r["fee_pct"]==0)}
    if not amounts:
        return report["recommendation"]["basis"]
    prices=sorted(amounts)

    if inputs.get("unit_cost") is None:
        return "先拿这件商品向顾客询价。进货价还没确定，现在无法算出卖一件能留下多少，也无法判断能否保本。"
    fees=[]
    if inputs.get("other_variable_cost") is None:
        fees.append("包装和运费")
    if inputs.get("fee_rate_pct") is None:
        fees.append("平台抽成")
    unknown="、".join(fees)
    target=inputs.get("min_unit_contribution")
    possible=[p for p in prices if amounts[p]>0 and (target is None or amounts[p]>=target)]
    compared=[prices[0],prices[-1]] if len(prices)>1 else prices
    explanation="，".join(f"卖 {p:g} 元剩 {amounts[p]:g} 元" for p in compared)
    if inputs.get("other_variable_cost") is None and inputs.get("fee_rate_pct") is None and not inputs.get("coupon"):
        explanation=f"扣掉每件 {inputs['unit_cost']:g} 元进价，"+explanation
    if unknown:
        explanation+=f"，还要从里面扣{unknown}。"
    else:
        explanation+="，这些钱还要用来付房租等固定开支。"
    if style=="fee_limit" and fees:
        threshold=target or 0
        limits="，".join(f"{p:g} 元这档最多还能扣 {amounts[p]-threshold:g} 元" if amounts[p]>=threshold
                        else f"{p:g} 元这档已经差 {threshold-amounts[p]:g} 元" for p in compared)
        return (f"按每件留 {target:g} 元的目标，" if target is not None else "按每件刚好保本算，")+limits+"。这里要扣的是"+unknown+"，房租另算。"
    if style=="experiment" and len(possible)>=2:
        return experiment(possible)
    best=report["recommendation"]["price"]
    trial=best
    if trial is None and possible:
        trial=min(possible) if inputs.get("goal")=="orders" else max(possible)
    if trial is None:
        return ("先别按这几档成交。" if unknown else "先别用这几档价格。")+explanation+(
            f"按已知成本，这些价格都达不到每件留 {target:g} 元且单件贡献为正的要求。" if target is not None
            else "连已知成本都没有留下余量。")
    if style=="brief":
        qualifier=("，费用核清后再决定实际卖价。" if fees else "，用实际付款情况决定要不要长期用。")
        return f"先报 {trial:g} 元试试{qualifier}"
    if best is not None:
        lead=f"先按 {trial:g} 元小批复测。"+report["recommendation"]["basis"]
    elif style=="explain":
        lead=("你想先出单，低一档可以先测顾客反应。" if inputs.get("goal")=="orders"
              else "我建议先测较高的一档，因为它给每件商品的费用留出了更多空间。" if len(prices)>1
              else "先看这档售价够不够覆盖成本。")
    else:
        item=inputs.get("name") or "商品"
        lead=f"这款{item}，我会先报 {trial:g} 元试水。"
    next_step=""
    if len(possible)>1 and style!="explain":
        next_step=" 记下有多少人看过、多少人付款，再决定要不要换一档。"
    return lead+" "+explanation+next_step

def summary(report, inputs=None, style="price"):
    inputs=inputs or {}
    if report.get("kind")=="conditional":
        return conditional_advice(report,inputs,style)
    if style=="experiment":
        eligible=[row["price"] for row in report["simulation"]["candidate_results"] if row["feasible"]]
        if len(eligible)>=2:
            return experiment(eligible)
        if eligible:
            return f"这次只有 {eligible[0]:g} 元达到你的目标。先记录这一档的客流、实付和退款，再挑一个过底线的价格作对照。"
        return report["recommendation"]["basis"]
    if style=="brief" and report["recommendation"]["price"] is not None:
        return f"先试卖 {report['recommendation']['price']:g} 元。"+report["recommendation"]["basis"]
    return store.summary(report)
