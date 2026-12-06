"""Per-turn changes and shop-owner pricing policy, using the existing economics engine."""
import math
import re
import unicodedata
from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_HALF_UP
from backend.pricing_engine import CostStructure, unit_economics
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
    values = dict(zip("零一二三四五六七八九", range(10)), 两=2)

    def digits(text):
        if all(ch in values for ch in text):
            return "".join(str(values[ch]) for ch in text)
        total = current = 0
        for ch in text:
            if ch in values:
                current = values[ch]
            else:
                total += (current or 1) * {"十":10,"百":100,"千":1000}[ch]
                current = 0
        return str(total + current)

    def spoken_percent(match):
        whole, fraction = match.groups()
        whole = whole if whole.isascii() else digits(whole)
        if fraction:
            whole += "." + "".join(ch if ch.isascii() else str(values[ch]) for ch in fraction)
        return whole + "%"

    s = re.sub(r"百分之([零一二两三四五六七八九十百千]+|\d+)(?:[点.]([零一二三四五六七八九\d]+))?", spoken_percent, s)
    return re.sub(r"[零一二两三四五六七八九十百千]+(?=块|元|美元|还是|或|件|[?？]|收)",
                  lambda m: digits(m[0]), s)


def assign(p,key,value,source,quote):
    if key not in FIELDS: return
    if key == "other_variable_cost":
        p.pop("_expense_parts", None)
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
        if key == "candidate_prices" and min(amounts)<=0: return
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
        "fixed_cost_per_unit":r"(?:每件|单件)?固定(?:成本|开支|费用)(?:分摊)?(?:每件|单件)?\s*(?:为|是|改为)?\s*"+NUM,
        "name":r"(背心|吊带衫|连衣裙|短袖|牛仔裤|防晒衣)",
        "fee_rate_pct":r"(?:抽成|(?:平台|渠道)(?:按售价|按成交价)?抽(?:取)?|渠道费率|平台费率|费率|手续费率)\s*(?:改为|改成|为|是)?\s*"+NUM+r"\s*[%％]?",
        "min_unit_contribution":r"(?:至少想剩|至少(?:要)?留|想留|只留|要留|最低贡献|每件留|贡献目标)\s*(?:下|改成|改为|是|为)?\s*"+NUM,
        "unit_cost":r"(?:进货(?:价|成本)?|拿货价?|进价|单件进货成本)\s*(?:改成|改为|为|是)?\s*"+NUM+r"(?![\d.]|\s*件)",
        "other_variable_cost":r"(?:打包寄出|包装(?:费)?(?:和|与|加|、)?运费|运费(?:和|与|加|、)包装(?:费)?|包装费?|其他费用|其他成本|其他变动成本)\s*(?:合计|总共|共计|一共|改为|改成|为|是)?\s*"+NUM,
    }
    for key,pattern in patterns.items():
        m=re.search(pattern,s)
        if m: assign(product,key,m[1],"user_input",m[0])
    if re.search(r"(?:无|没有|免)(?:平台|渠道)?(?:抽成|手续费|佣金)",s):
        assign(product,"fee_rate_pct",0,"user_input",s)
    equal_expenses = re.search(r"(?:包装费?[和与、]运费|运费[和与、]包装费?)(?:都[是为]|各(?:是|为)?)\s*" + NUM, s)
    if equal_expenses:
        assign(product, "other_variable_cost", Decimal(equal_expenses[1]) * 2, "user_input", equal_expenses[0])
    pack = re.search(r"包装费?\s*" + NUM + r"\s*元",s)
    freight = re.search(r"(?:运费|物流费)\s*" + NUM + r"\s*元",s)
    if pack and freight:
        total = Decimal(pack[1]) + Decimal(freight[1])
        assign(product,"other_variable_cost",total,"user_input",s)
    m=re.search(NUM+r"\s*(?:元|块)?\s*(?:还是|或(?:者)?|对比|和)\s*"+NUM+r"\s*(?:元|块)?",s)
    multi = re.search(r"(?:候选(?:售价|价格|价)?|比较|对比|试卖价)(?:分别)?(?:是|为)?\s*"
                      r"([0-9]+(?:\.[0-9]{1,2})?\s*元?(?:\s*(?:、|,|，|/|和|或)\s*[0-9]+(?:\.[0-9]{1,2})?\s*元?){2,11})(?![0-9.])",s)
    if multi:
        values = re.findall(r"[0-9]+(?:\.[0-9]{1,2})?", multi[1])
        assign(product,"candidate_prices",",".join(values),"user_input",multi[0])
    elif m:
        assign(product,"candidate_prices",m[1]+","+m[2],"user_input",m[0])
    else:
        trial = re.search(r"(?:如果卖|换成卖|试卖|改卖|卖到|只看)\s*"+NUM+r"\s*(?:元|块)",s)
        if not trial:
            trial = re.search(r"(?:卖|售价|标价|挂价|定价)\s*"+NUM+r"\s*(?:元|块)[，, ]*(?:每(?:卖一|一)?件|一件|还(?:能)?剩|能留)",s)
        if not trial and not product.get("candidate_prices"):
            trial = re.search(NUM+r"\s*(?:元|块)(?:一件)?[，, ]*(?:会不会|是不是|卖得|卖|定得)?(?:太贵|贵不贵|贵了吗|贵吗|合适吗|值不值)",s)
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
        key=pending[0]
        plain=re.fullmatch(NUM+r"\s*(?:块钱|块|元|%|件)?[。！]?",s)
        if key=="name" and re.fullmatch(r"[\w\u4e00-\u9fff ]{1,24}",s) and not plain:
            assign(product,key,s,"user_input",s)
        if plain and key not in {"name","brand","style_code"}:
            assign(product,key,plain[1],"user_input",s)

    apply_corrections(product, s)


def apply_corrections(product, s):
    # In a correction the first number is historical. Bind the replacement
    # to its field before any model-suggested changes or ledger reconciliation.
    labels = {"fee_rate_pct": r"抽成|费率|佣金|手续费率",
              "unit_cost": r"进价|拿货价|进货价|进货成本",
              "other_variable_cost": r"其他费用|附加费用|包装和运费(?:合计)?",
              "min_unit_contribution": r"最低贡献|贡献目标"}
    for field, label in labels.items():
        correction = re.search(r"(?:" + label + r")\s*(?:从|由|原来是?|原先是?)?\s*" + NUM
                               + r"\s*(?:元|%|块)?\s*(?:改成|改为|调到|调至|变成|变为|调整为|更正为)\s*"
                               + r"(-?\d+(?:\.\d+)?)\s*(?:%|元|块)?", s)
        if correction:
            new_value = Decimal(correction[2])
            if field == "fee_rate_pct" and not 0 <= new_value < 100:
                product["invalid_fee"] = correction[2]
                product.pop(field, None)
            else:
                assign(product, field, correction[2], "user_input", correction[0])
                if field == "fee_rate_pct":
                    product.pop("invalid_fee", None)


# A correction or a what-if about one unit cost. Keep compound questions on
# the regular dialogue path so other explicit facts still get processed.
_REVISION = re.compile(
    r"(?:刚问了(?:老板|供应商)[, ]*|更正(?:一下)?[, ]*|确认[, ]*|确定[, ]*|那[, ]*)?"
    r"(?P<trial>如果|要是|假如|假设)?(?:每件)?"
    r"(?P<label>进价|进货价|进货成本|拿货价|包装和运费合计|附加费用合计|其他费用合计|包装费?|运费|物流费)"
    r"(?:不是[ ]*\d+(?:\.\d{1,2})?(?:块钱?|元)?[, ]*(?:而是|是)|"
    r"(?:(?:从|由)\d+(?:\.\d{1,2})?(?:块钱?|元)?)?(?:涨到|降到|变成|调到|改成|改为|更正为))"
    r"(?P<value>\d{1,8}(?:\.\d{1,2})?)(?:块钱?|元)?"
    r"(?:[, ]*(?:其他(?:都)?不变|其余不变|再算一次|重新算|每件(?:还能|能)?(?:留|剩)多少(?:钱)?|呢))*[?!.。 ]*"
)

def cost_revision(text, product):
    match = _REVISION.fullmatch(normalize(text).replace(" ", ""))
    if not match:
        return None
    label = match["label"]
    amount = Decimal(match["value"])
    field = "unit_cost" if label in ("进价","进货价","进货成本","拿货价") else "other_variable_cost"
    result = dict(field=field, amount=float(amount), label=label, trial=bool(match["trial"]))
    if amount > 10000000:
        return {**result, "issue":"金额超过可录入范围，请核对每件金额。"}
    if label not in ("包装","包装费","运费","物流费"):
        return result
    total = product.get(field)
    parts = dict(product.get("_expense_parts") or {})
    if not parts:
        quote = normalize(product.get("_quotes", {}).get(field, ""))
        for part, pattern in (("包装", r"包装费?"), ("运费", r"(?:运费|物流费)")):
            old = re.search(pattern + r"\s*(?:为|是)?\s*" + NUM, quote)
            if old:
                parts[part] = float(old[1])
    if total is None or sum((Decimal(str(v)) for v in parts.values()), Decimal(0)) != Decimal(str(total)):
        return {**result, "issue":f"要按新{label}重算，请告诉我变更后每件包装、运费和其他附加费用合计多少元。"}
    part = "包装" if label.startswith("包装") else "运费"
    parts[part] = float(amount)
    aggregate = sum(Decimal(str(v)) for v in parts.values())
    if aggregate > 10000000:
        return {**result, "issue":"逐件费用合计超过可录入范围，请核对金额。"}
    return {**result, "amount":float(aggregate), "parts":parts}

def missing(p):
    absent = [k for k in QUESTIONS if p.get(k) is None]
    return sorted(absent, key=lambda k: k in p.get("unknown_fields", []))[:3]

def cost_after_discounts(p):
    coupon = p.get("coupon",{})
    cost = Decimal(str(p["unit_cost"])) + Decimal(str(p["other_variable_cost"])) + Decimal(str(merchant_share(coupon)))
    if coupon.get("basis") == "net":
        cost -= Decimal(str(coupon.get("amount",0))) * Decimal(str(p["fee_rate_pct"])) / 100
    return cost

def settlement_fee(price, coupon, fee_pct):
    """PriceDesk's per-item settlement convention: round the fee once, to cents."""
    base = Decimal(str(price))
    if coupon.get("basis") == "net":
        base -= Decimal(str(coupon.get("amount", 0)))
    return (base * Decimal(str(fee_pct)) / 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def contribution(p, price):
    coupon = p.get("coupon", {})
    costs = CostStructure(unit_cogs=p["unit_cost"], other_variable_cost_per_unit=p["other_variable_cost"])
    # The engine supplies pre-fee contribution. The amount paid by this merchant
    # and the platform's per-item settlement are then applied exactly once.
    before_fee = Decimal(str(unit_economics(price, costs)["unit_contribution"]))
    return before_fee - Decimal(str(merchant_share(coupon))) - settlement_fee(price, coupon, p["fee_rate_pct"])


def minimum_price(p, cost, retained, amount, target):
    # The continuous bound brackets the search. Cent rounding can put the
    # actual first feasible price below it (especially near 100% commission).
    low = int(amount * 100)
    high = max(low, int(((cost + target) * 100 / retained).to_integral_value(rounding=ROUND_CEILING)) + 1)
    while low < high:
        middle = (low + high) // 2
        if middle and contribution(p, middle / 100) >= target:
            high = middle
        else:
            low = middle + 1
    return low / 100


def report(p,extra):
    supplied=p.get("candidate_prices",[])
    retained = 1 - Decimal(str(p["fee_rate_pct"])) / 100
    cost = cost_after_discounts(p)
    amount = Decimal(str(p.get("coupon",{}).get("amount",0)))
    target = Decimal(str(p["min_unit_contribution"]))
    floor = minimum_price(p, cost, retained, amount, target)
    trial = max(1, math.ceil(floor))
    if contribution(p, trial) <= 0:
        trial += 1
    candidates=supplied or [float(trial)]
    rows=[]
    for price in candidates:
        left=float(round(contribution(p, price), 4))
        rows.append({"price":price,"unit_contribution":left,"feasible":price>=floor and left>0,"scenarios":[]})
    ok=[row["price"] for row in rows if row["feasible"]]
    chosen=(min(ok) if p.get("goal")=="orders" else max(ok)) if ok else None
    if not chosen: basis="当前没有达到贡献目标且有正贡献的候选价，请调整候选价或成本。"
    elif not supplied: basis="无店主候选价，以贡献底线向上取整到元，作为小批试卖起点。"
    elif len(ok)==1: basis="只有这一档同时达到店主贡献目标且有正贡献。"
    elif p.get("goal")=="orders": basis="你要先试成交，先试过底线的较低一档。"
    else: basis="按单件贡献优先，在过底线的候选价中先试较高一档。"
    if len(ok)>1 and not p.get("goal"):
        chosen=None
        basis=f"两种目标对应不同选择：优先成交可试较低的 {min(ok):g} 元；优先单件贡献可试 {max(ok):g} 元。"
    simulation={"candidate_results":rows,"price_floor":floor}
    if p.get("quantity", 0)>500:
        simulation["scenario_notice"]="本次库存较大，仅展示单件测算。大批量需求情景需另行校准。"
    if amount:
        simulation["scenario_notice"]="已按用券条件计算单件贡献。券对销量的影响需要实际试卖数据。"
    scenarios=extra.get("scenarios")
    if scenarios and not amount and 0 < p.get("quantity",0)<=500 and len(candidates)>=2:
        sim=simulate_price_scenarios({**p,"candidate_prices":candidates,"reference_price":p.get("reference_price",candidates[0]),
                                      "inventory_units":p["quantity"],"scenarios":scenarios})
        for row,s in zip(rows,sim["candidate_results"]):
            row["scenarios"]=s.get("scenarios",[]) if row["feasible"] else []
        simulation.update({k:v for k,v in sim.items() if k not in {"candidate_results","price_floor"}})
    return {"product":p,"recommendation":{"price":chosen,"basis":basis},"simulation":simulation,
            "risks":assess_pricing_risks(extra.get("risk_inputs",{})),"human_approval_required":True,
            "auto_execute":False,"calculation_tool":"backend.pricing_engine.unit_economics","evidence_notice":"单件贡献未扣店铺固定开支。销量情景仅供试算，不能证明实际销量。"}

def summary(r):
    result=r["recommendation"]
    start=f"建议先试卖 {result['price']:g} 元。" if result["price"] is not None else f"这些报价都不合适，贡献底线是 {r['simulation']['price_floor']:.2f} 元。"
    rows=r["simulation"]["candidate_results"]
    if result["price"] is None and any(row["feasible"] for row in rows):
        start=""
    details="；".join(f"{x['price']:g} 元每件留下 {x['unit_contribution']:.2f} 元" for x in rows)
    return start+result["basis"]+(("\n"+details+"。") if details else "")+"\n先记录相近时段的访客和成交，再判断要不要调价。"
