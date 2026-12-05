"""Per-turn changes and shop-owner pricing policy, using the existing economics engine."""
import math
import re
import unicodedata
from decimal import Decimal, InvalidOperation, ROUND_CEILING
from backend.price_scenarios import simulate_price_scenarios
from backend.pricing_risks import assess_pricing_risks
from backend.gpt_dialogue import FIELDS
from backend.shop_questions import merchant_share

NUM=r"(\d+(?:\.\d{1,2})?)"
QUESTIONS={"name":"这次想给哪件商品定价？","unit_cost":"一件的进货成本是多少元？",
    "other_variable_cost":"每件的包装、运费等其他费用一共多少元？没有请说 0。",
    "fee_rate_pct":"渠道抽成是多少？线下没有抽成可以说 0%。",
    "min_unit_contribution":"扣掉上述费用后，你希望一件至少留下多少元？"}

def normalize(s):
    s = unicodedata.normalize("NFKC",s).strip()
    def digits(m):
        values = dict(zip("零一二三四五六七八九",range(10)), 两=2)
        total = current = 0
        for ch in m[0]:
            if ch in values:
                current = values[ch]
            else:
                total += (current or 1) * {"十":10,"百":100,"千":1000}[ch]
                current = 0
        return str(total + current)
    return re.sub(r"[零一二两三四五六七八九十百千]+(?=块|元|美元|还是|[?？]|收)", digits, s)

def assign(p,key,value,source,quote):
    if key not in FIELDS: return
    if value is None or str(value).strip().lower() in {"unknown","未知","暂时未知","不清楚"}:
        p.pop(key,None)
        if key not in p.setdefault("unknown_fields",[]): p["unknown_fields"].append(key)
    elif key in ("name","brand","style_code"):
        if not isinstance(value,str) or not 1<=len(value)<=80: return
        p[key]=value
    elif key=="goal":
        if value not in ("orders","contribution"): return
        p[key]=value
    else:
        vals=str(value).replace("，",",").split(",") if key=="candidate_prices" else [str(value)]
        if not vals or len(vals)>20: return
        try: amounts=[Decimal(i.strip()) for i in vals]
        except InvalidOperation: return
        if any(not x.is_finite() or x<0 or x>10000000 or x.as_tuple().exponent < -2 for x in amounts): return
        if key in ("candidate_prices","quantity") and min(amounts)<=0: return
        if key=="fee_rate_pct" and amounts[0]>=100: return
        if key in ("quantity","tryons","purchases") and amounts[0]!=int(amounts[0]): return
        if key=="candidate_prices": p[key]=sorted(set(map(float,amounts)))
        else: p[key]=int(amounts[0]) if key in ("quantity","tryons","purchases") else float(amounts[0])
    if key in p: p["unknown_fields"]=[k for k in p.get("unknown_fields",[]) if k!=key]
    p.setdefault("_sources",{})[key]=source
    p.setdefault("_quotes",{})[key]=quote

def local_changes(text,product,pending):
    s=normalize(text)
    patterns={
        "name":r"(背心|吊带衫|连衣裙|短袖|牛仔裤|防晒衣)",
        "fee_rate_pct":r"(?:抽成|渠道费率|平台费率|费率|手续费率)\s*(?:改为|改成|为|是)?\s*"+NUM+r"\s*[%％]?",
        "min_unit_contribution":r"(?:至少想剩|至少留|想留|只留|要留|最低贡献|每件留|贡献目标)\s*(?:下|改成|改为|是|为)?\s*"+NUM,
        "unit_cost":r"(?:进货(?:价|成本)?|拿货价?|进价|单件进货成本)\s*(?:改成|改为|为|是)?\s*"+NUM+r"(?![\d.]|\s*件)",
        "other_variable_cost":r"(?:打包寄出|包装和运费|包装运费|包装费?|其他费用|其他成本|其他变动成本)\s*(?:一共|改为|改成|为|是)?\s*"+NUM,
    }
    for key,pattern in patterns.items():
        m=re.search(pattern,s)
        if m: assign(product,key,m[1],"user_input",m[0])
    if re.search(r"(?:无|没有|免)(?:平台|渠道)?(?:抽成|手续费|佣金)",s):
        assign(product,"fee_rate_pct",0,"user_input",s)
    pack = re.search(r"包装费?\s*" + NUM + r"\s*元",s)
    freight = re.search(r"(?:运费|物流费)\s*" + NUM + r"\s*元",s)
    if pack and freight:
        total = Decimal(pack[1]) + Decimal(freight[1])
        assign(product,"other_variable_cost",total,"user_input",s)
    m=re.search(NUM+r"\s*(?:元|块)?\s*(?:还是|或者|对比|和)\s*"+NUM+r"\s*(?:元|块)?",s)
    if m:
        assign(product,"candidate_prices",m[1]+","+m[2],"user_input",m[0])
    else:
        trial = re.search(r"(?:如果卖|换成卖|试卖|改卖|卖到|只看)\s*"+NUM+r"\s*(?:元|块)",s)
        if trial:
            assign(product,"candidate_prices",trial[1],"user_input",trial[0])
    for phrase,goal in [("先试成交","orders"),("优先成交","orders"),("走量","orders"),("优先单件贡献","contribution"),("优先利润","contribution")]:
        if phrase in s: assign(product,"goal",goal,"user_input",phrase)
    if re.search(r"(?:平台|渠道)?(?:抽成|佣金|手续费)(?:为|是)?(?:零|没有|免收)",s):
        assign(product,"fee_rate_pct",0,"user_input",s)
    fee = re.search(r"每卖" + NUM + r"(?:元|块)?收" + NUM, s)
    if fee and float(fee[1]) > 0:
        assign(product,"fee_rate_pct",round(float(fee[2])*100/float(fee[1]),2),"user_input",fee[0])
    per_sold = re.search(r"(?:卖掉|售出|卖出)才(?:用|付|产生的?)?(?:包装费?|运费)\s*"+NUM,s)
    if per_sold:
        assign(product,"other_variable_cost",per_sold[1],"user_input",per_sold[0])
    if pending:
        if re.fullmatch(r"(暂时)?(跳过|未知|不知道|不确定|不清楚)[。！]?", s):
            assign(product,pending[0],None,"user_input",s)
            return
        key=pending[0]
        plain=re.fullmatch(NUM+r"\s*(?:块钱|块|元|%|件)?[。！]?",s)
        if key=="name" and re.fullmatch(r"[\w\u4e00-\u9fff ]{1,24}",s) and not plain:
            assign(product,key,s,"user_input",s)
        if plain and key not in {"name","brand","style_code"}:
            assign(product,key,plain[1],"user_input",s)

def missing(p):
    absent = [k for k in QUESTIONS if p.get(k) is None]
    return sorted(absent, key=lambda k: k in p.get("unknown_fields", []))[:3]

def cost_after_discounts(p):
    coupon = p.get("coupon",{})
    cost = Decimal(str(p["unit_cost"])) + Decimal(str(p["other_variable_cost"])) + Decimal(str(merchant_share(coupon)))
    if coupon.get("basis") == "net":
        cost -= Decimal(str(coupon.get("amount",0))) * Decimal(str(p["fee_rate_pct"])) / 100
    return cost

def contribution(p,price):
    return Decimal(str(price)) * (1 - Decimal(str(p["fee_rate_pct"])) / 100) - cost_after_discounts(p)

def report(p,extra):
    supplied=p.get("candidate_prices",[])
    retained = 1 - Decimal(str(p["fee_rate_pct"])) / 100
    cost = cost_after_discounts(p)
    amount = Decimal(str(p.get("coupon",{}).get("amount",0)))
    target = Decimal(str(p["min_unit_contribution"]))
    floor = float(max(amount, (cost + target) / retained).quantize(Decimal("0.01"), rounding=ROUND_CEILING))
    trial = max(1, math.ceil(floor))
    if Decimal(trial) * retained <= cost:
        trial += 1
    candidates=supplied or [float(trial)]
    rows=[]
    for price in candidates:
        left=float(round(Decimal(str(price)) * retained - cost, 4))
        rows.append({"price":price,"unit_contribution":left,"feasible":price>=floor and left>0,"scenarios":[]})
    ok=[row["price"] for row in rows if row["feasible"]]
    chosen=(min(ok) if p.get("goal")=="orders" else max(ok)) if ok else None
    if not chosen: basis="当前没有达到贡献目标且有正贡献的候选价，请调整候选价或成本。"
    elif not supplied: basis="无店主候选价，以贡献底线向上取整到元，作为小批试卖起点。"
    elif len(ok)==1: basis="只有这一档同时达到店主贡献目标且有正贡献。"
    elif p.get("goal")=="orders": basis="你要先试成交，先试过底线的较低一档。"
    else: basis="按单件贡献优先，在过底线的候选价中先试较高一档。"
    simulation={"candidate_results":rows,"price_floor":floor}
    if p.get("quantity", 0)>500:
        simulation["scenario_notice"]="本次库存较大，仅展示单件测算。大批量需求情景需另行校准。"
    if amount:
        simulation["scenario_notice"]="已按用券条件计算单件贡献。券对销量的影响需要实际试卖数据。"
    if not amount and 0 < p.get("quantity", 0) <= 500 and len(candidates)>=2:
        # Illustrative scenarios are distinct from the owner's constraint-based recommendation.
        scenarios=extra.get("scenarios") or [{"name":n,"reference_units":p["quantity"]*ratio,
            "elasticity":e,"evidence_label":"simulated"} for n,ratio,e in
            [("保守",0.5,-1.6),("中性",1,-1.2),("乐观",1.3,-0.8)]]
        sim=simulate_price_scenarios({**p,"candidate_prices":candidates,"reference_price":p.get("reference_price",candidates[0]),
                                      "inventory_units":p["quantity"],"scenarios":scenarios})
        for row,s in zip(rows,sim["candidate_results"]):
            row["scenarios"]=s.get("scenarios",[]) if row["feasible"] else []
        simulation.update({k:v for k,v in sim.items() if k not in {"candidate_results","price_floor"}})
        if not p.get("goal") and ok:
            def base_profit(row):
                base = next((sc for sc in row["scenarios"] if sc["name"] == "中性"), row["scenarios"][0])
                return base["contribution_profit"]
            chosen = max((row for row in rows if row["feasible"]), key=base_profit)["price"]
            basis = "按中性情景（缺省取首个情景）比较过底线各档的期间贡献利润。需求参数是试算假设。"
    return {"product":p,"recommendation":{"price":chosen,"basis":basis},"simulation":simulation,
            "risks":assess_pricing_risks(extra.get("risk_inputs",{})),"human_approval_required":True,
            "auto_execute":False,"evidence_notice":"单件贡献未扣店铺固定开支。销量情景仅供试算，不能证明实际销量。"}

def summary(r):
    result=r["recommendation"]
    start=f"建议先试卖 {result['price']:g} 元。" if result["price"] is not None else f"这些报价都不合适，贡献底线是 {r['simulation']['price_floor']:.2f} 元。"
    rows=r["simulation"]["candidate_results"]
    details="；".join(f"{x['price']:g} 元每件留下 {x['unit_contribution']:.2f} 元" for x in rows)
    return start+result["basis"]+(("\n"+details+"。") if details else "")+"\n先记录相近时段的访客和成交，再判断要不要调价。"
