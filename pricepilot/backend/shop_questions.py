"""Follow-up questions whose answer depends on more than a price comparison."""
import re
from decimal import Decimal, ROUND_CEILING

AMOUNT = r"(\d+(?:\.\d{1,2})?)"
def decimal_value(number):
    return Decimal(str(number))


ITEM_NAME = re.compile(r"(?:商品名称|品名)(?:是|为|[：:])\s*([^，。；,;！？?!]{1,80})")
ITEM_SPEC = re.compile(r"(?:销售规格|商品规格)(?:是|为|[：:])\s*([^，。；,;！？?!]{1,80})")


def restore_label(product, history):
    code = product.get("style_code")
    if not code or product.get("spec"):
        return
    for turn in reversed(history):
        if turn.get("role") != "user":
            continue
        text = turn.get("text", "")
        identity = re.search(r"(?:货号|款号|SKU)\s*(?:是|为|[：:])?\s*([a-z0-9_-]+)", text, re.I)
        if not identity:
            continue
        if identity[1].casefold() != str(code).casefold():
            break
        spec = ITEM_SPEC.search(text)
        if spec:
            product["spec"] = spec[1].strip()
            name = ITEM_NAME.search(text)
            if name and (product.get("name") or "") in name[1]:
                product["name"] = name[1].strip()
            break


def product_detail_reply(product, text):
    """Answer a direct catalog question from the current item's recorded details."""
    subject = re.split(r"(?:我(?:只)?问的是|我只想知道|我想问的是)",text)[-1]
    if re.search(r"商品名称|(?:销售|商品)规格[是为：:]|改为|改成|更新为|更正为",subject):
        return ""
    if not re.search(r"[？?]|多少|什么|怎么|如何|解释|告诉我|再说一遍",subject):
        return ""
    if re.search(r"同款|行情|价格|比价|报价|定价|售价|成本|能剩|卖多少|赚|试卖|抽成|利润|降价|评价|偏大|偏小|销量|合不合|合适|选哪|适合|退货|怎么量|如何测|怎么测",subject):
        return ""
    if re.search(r"尺码|腰围|裤内长|规格",subject) and re.search(
            r"(?:尺码|腰围|裤内长|规格)(?:.{0,3}是多少|是(?:什么|啥)|多少|怎么(?:看|读|理解|解释)|是什么意思)|"
            r"(?:解释|介绍|再说一遍|告诉我)|(?:什么|哪个)(?:尺码|规格)",subject):
        spec = product.get("spec")
        if not spec:
            return "档案里还没有这件商品的规格。把标签上的尺码或规格发给我，我可以按原文解释。"
        answer = f"你录入的规格是{spec}。"
        if "腰围" in spec and "裤内长" in spec:
            answer += "腰围指腰部一圈，裤内长指从裆部沿裤腿内侧到裤脚的长度。"
        return answer
    if re.search(r"(?:货号|款号|型号)(?:是(?:什么|多少|哪)|多少|是啥)",subject):
        return ("这件商品的款号是 " + product["style_code"] + "。") if product.get("style_code") else "档案里还没有这件商品的款号。"
    return ""


def coupon_terms(p, s):
    if re.search(r"无券|不用券|没有(?:店铺|优惠)?券|取消(?:店铺|优惠)?券", s):
        p.pop("coupon", None)
        return
    if "coupon" not in p and not re.search(r"(?:用|发|张|元|块|优惠|满减|店铺|平台|商家)券|券额|券面额", s):
        return
    coupon = p.setdefault("coupon", {})
    amount = re.search(AMOUNT + r"\s*(?:块|元)(?:的)?(?:店铺|优惠|平台|商家)?券", s)
    if not amount:
        amount = re.search(r"(?:券额|券面额|减免|店铺券|优惠券|满减券)\s*(?:改为|是|为)?\s*" + AMOUNT, s)
    if amount:
        coupon["amount"] = float(amount[1])
    # A full transfer of liability invalidates a previous split.
    store_party = r"(?:我们|我方|我|本店|店铺|店里|商家|卖家|店家)"
    self_funded = re.search(store_party + r"(?:自己)?(?:全额|全部)?(?:承担|出资|出钱|掏钱|出)(?!售)", s)
    funded = re.search(r"平台(?:自己)?(?:全额|全部|全)?(?:承担|补贴|出资|出钱|补给(?:我|店里)|补给商家|出券款|出(?=呢|[。！？，,]|$))", s)
    if self_funded or funded:
        coupon["payer"] = "store" if self_funded and (not funded or self_funded.start() > funded.start()) else "platform"
        coupon.pop("share", None)
    if re.search(r"(?:双方|一起|各自|共同)(?:承担|出资|分摊)|(?:优惠券|券额|这张券).{0,4}分摊|^分摊[。！]?$", s):
        coupon["payer"] = "shared"
        coupon.pop("share", None)
    share = re.search(store_party + r"(?:实际)?(?:承担|出资|分摊)\s*" + AMOUNT, s)
    if share and not re.match(r"(?:元|块)(?:的)?券", s[share.end():]) and "全额" not in share[0]:
        coupon.update(payer="shared", share=float(share[1]))
    if re.search(r"商家全额|我出全额|我方承担|我们出",s) and not share:
        coupon["payer"] = "store"
    if re.search(r"按(?:买家)?(?:券后|实付)|券后.{0,5}(?:抽|计费|收取)|^券后(?:价)?[。！]?$", s):
        coupon["basis"] = "net"
    elif re.search(r"券前|按原价|按标价", s):
        coupon["basis"] = "gross"


def merchant_share(coupon):
    if coupon.get("payer") == "store":
        return coupon["amount"]
    return coupon.get("share",0) if coupon.get("payer") == "shared" else 0


def batch_costs(p, text):
    if not p.get("yield_unresolved") and not re.search(r"报损|损耗|损耗率",text):
        return
    made = re.search(r"(?:生产|做|制作|烤|进货)\s*(\d+)\s*(?:个|件|份)",text)
    sold = re.search(r"(?:只能卖|预计卖出|预计能卖|能售出)\s*(\d+)\s*(?:个|件|份)",text)
    ingredient = re.search(r"每(?:个|件|份)(?:原料|材料)(?:成本|费)?\s*" + AMOUNT,text)
    if not (made and sold and ingredient and 0 < int(sold[1]) <= int(made[1])):
        p["yield_unresolved"] = True
        return
    # Round cost upward to a cent so a quoted price cannot understate the loss allowance.
    cost = decimal_value(made[1])*decimal_value(ingredient[1])/decimal_value(sold[1])
    p["unit_cost"] = float(cost.quantize(Decimal("0.01"),rounding=ROUND_CEILING))
    p["batch_yield"] = {"produced":int(made[1]),"expected_sold":int(sold[1]),"material_each":float(ingredient[1])}
    p.pop("yield_unresolved",None)
    if "面包" in text and not p.get("name"):
        p["name"]="面包"
    if re.search(r"不抽成",text):
        p["fee_rate_pct"]=0.0


def collect(p, text):
    batch_costs(p,text)
    coupon_terms(p, text)
    current = re.search(r"(?:(?:目前|现在|当前)(?:售价|卖|价)|(?:当前)?标价|标(?=\s*\d))\s*" + AMOUNT,text)
    if current:
        p["reference_price"] = float(current[1])
    tried = re.search(r"(\d+)\s*(?:个)?人试穿|试穿(?:了|人数)?\s*(\d+)\s*人",text)
    bought = re.search(r"(\d+)\s*(?:人|笔|单)(?:成交|购买|买了|买(?=[,，。;；\s]|$))|成交(?:了)?\s*(\d+)\s*(?:人|单)",text)
    if tried:
        p["tryons"]=int(tried[1] or tried[2])
    if bought:
        p["purchases"]=int(bought[1] or bought[2])
    elif re.search(r"没人买|零成交|零单|没有成交|无人购买|没人成交",text):
        p["purchases"]=0
    elif tried:
        p.pop("purchases", None)
    fee_text = re.search(r"(?:\d+(?:\.\d+)?\s*%)",text)
    if "invalid_fee" in p and fee_text and re.fullmatch(r"(?:是|实际是)?\s*\d+(?:\.\d+)?%[。！]?",text):
        value=float(fee_text[0][:-1])
        if value < 100:
            p["fee_rate_pct"]=value
            p.pop("invalid_fee",None)
    rent = re.search(r"(?:每月|月)?(?:房租|租金)\s*(?:是|为|改为)?\s*" + AMOUNT, text)
    if rent:
        p["rent"] = float(rent[1])
    fee = re.search(r"(?:抽成|费率|佣金)\s*(?:改为|改成|为|是)?\s*(-?\d+(?:\.\d+)?)\s*%",text)
    if fee:
        if not 0 <= float(fee[1]) < 100:
            p["invalid_fee"] = fee[1]
            p.pop("fee_rate_pct", None)
        else:
            p.pop("invalid_fee", None)
    elif re.search(r"(?:无|没有|免)(?:平台|渠道)?(?:抽成|佣金)",text):
        p.pop("invalid_fee",None)
    dollar = re.search(AMOUNT + r"\s*(?:美元|美金|USD)?\s*(?:还是|或者|和)\s*" + AMOUNT + r"\s*(?:美元|美金|USD)", text, re.I)
    if dollar:
        p["usd_prices"] = [float(dollar[1]),float(dollar[2])]
    elif re.search(r"美元|美金|USD",text,re.I) and not re.search(r"汇率|换|兑",text):
        single = re.search(AMOUNT+r"\s*(?:美元|美金|USD)",text,re.I)
        if single:
            p["usd_prices"] = [float(single[1])]
    elif "usd_prices" in p and re.search(r"(?:改用|改为|都按|改成|只看)人民币",text):
        p.pop("usd_prices",None)
    fx = re.search(r"(?:结算汇率|汇率|(?:1|一)美元(?:换|按|兑))\s*(?:是|为|按)?\s*(\d+(?:\.\d+)?)",text)
    if not fx and p.get("usd_prices") and not p.get("usd_rate"):
        fx = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*[。]?",text)
    if fx and 0 < float(fx[1]) < 100:
        p["usd_rate"] = float(fx[1])
    if p.get("usd_prices"):
        if p.get("usd_rate"):
            p["candidate_prices"] = [float((decimal_value(x)*decimal_value(p["usd_rate"])).quantize(decimal_value("0.01"))) for x in p["usd_prices"]]
        else:
            p.pop("candidate_prices",None)


def blocking_question(p):
    if p.get("yield_unresolved"):
        return "batch_yield", "要把报损算进成本，请补充这批做多少件、每件材料成本、预计能售出多少件。"
    if "invalid_fee" in p:
        return "fee_rate_pct", f"你刚填的抽成是 {p['invalid_fee']}%。请确认实际费率，输入 0% 到低于 100% 的数，我再重算。"
    if p.get("usd_prices") and not p.get("usd_rate"):
        return "usd_rate", "候选售价是美元，成本按人民币记。你实际结算时 1 美元能换多少人民币？发“汇率 7.2”这样的格式，我再按你的汇率算。"
    if "coupon" in p:
        c = p["coupon"]
        if "amount" not in c:
            return "coupon.amount", "每张券实际减多少元？这里按一件商品用一张券计算。"
        if c.get("payer") == "shared" and ("share" not in c or c["share"] > c["amount"]):
            return "coupon.share", "这张券由双方分摊。请先给出每件商家实际承担的券额。"
        if "payer" not in c:
            return "coupon.payer", "这张券是商家全额承担，还是平台全额补贴？"
        if "basis" not in c and p.get("fee_rate_pct") != 0:
            return "coupon.basis", "平台按券前标价还是券后实付抽成？这会改变每件实际留下的钱。"
        if any(x < c["amount"] for x in (p.get("candidate_prices") or ([p["reference_price"]] if p.get("reference_price") else []))):
            return "coupon.eligibility", "候选标价低于券额，这张券能使用的最低订单金额是多少？请先给出符合用券条件的候选价。"
    return None



def direct(p, report, text, focus):
    """Return the reply and, when justified, update the card's chosen trial price."""
    if focus == "market" or re.search(r"哪里查价|查(?:一下|查)?同款|(?:竞品|市场)(?:报价|卖多少)",text):
        return "打开「商品比价」，按款号、面料和规格搜索。选中同规格、优惠条件也相符的报价后，它会出现在本次定价报告里。"
    sim = report["simulation"] if report else {}
    rows = sim.get("candidate_results",[])
    if focus == "rent" or re.search(r"房租|租金|覆盖固定|保本件数",text):
        if "rent" not in p:
            return "按哪个月租金额计算？再告诉我准备采用哪档售价，我就能算出每月至少卖几件。"
        if not p.get("candidate_prices") and not p.get("reference_price"):
            return f"房租按每月 {p['rent']:g} 元记。请给一个你实际准备卖的价格，我按它算需要卖多少件。"
        if not rows or (not p.get("candidate_prices") and p.get("reference_price")):
            amounts = p.get("candidate_prices") or ([p["reference_price"]] if p.get("reference_price") else [])
            if not amounts or any(k not in p for k in ("unit_cost","other_variable_cost","fee_rate_pct")):
                return "要算房租保本件数，还需要实际售价、进货成本、每件其他费用和抽成。请补上当前商品档案里缺的那项。"
            from backend.store_dialogue import contribution
            rows = [{"price":price,"unit_contribution":float(contribution(p,price))} for price in amounts]
        def units(row):
            left = row["unit_contribution"]
            if left <= 0:
                return f"按 {row['price']:g} 元卖，每件贡献 {left:.2f} 元，无法用这档售价覆盖房租。"
            count = int((decimal_value(p["rent"])/decimal_value(left)).to_integral_value(rounding=ROUND_CEILING))
            return f"按 {row['price']:g} 元卖，每月至少卖 {count} 件才能覆盖 {p['rent']:g} 元房租。每件留下 {left:.2f} 元，房租除以单件贡献后向上取整。"
        return "\n".join(map(units,rows))+"\n这个件数只覆盖你列出的房租。"
    if not report:
        return ""
    if focus == "adjust" or re.search(r"该不该调价|要不要(?:降|调)价|(?:零成交|没人买).*调价|试穿.*成交|试穿.*没人买",text):
        current = re.search(r"(?:(?:目前|现在|当前)(?:售价|卖|价)|(?:当前)?标价|标(?=\s*\d))\s*" + AMOUNT,text)
        current_price = float(current[1]) if current else p.get("reference_price")
        denom, n = p.get("tryons"), p.get("purchases")
        if not current_price or n is None or denom is None:
            return "先确认现价，以及同一时段有多少人试穿、其中多少人成交。有了这三个数，才能判断先查款式还是小范围试价。"
        if not denom or n > denom:
            return "请分别报同一批试穿顾客的人数和其中的成交人数，我再按同一口径比较。"
        feasible = [r["price"] for r in rows if r["feasible"] and r["price"] < current_price]
        if n == 0 and feasible:
            price = max(feasible)
            decision = f"先在明天一个可比时段试 {price:g} 元，暂时保留其他时段 {current_price:g} 元。试价仍达你的单件贡献目标。"
        elif n == 0:
            price = current_price if any(r["price"] == current_price and r["feasible"] for r in rows) else None
            decision = "先记录顾客试穿后放弃的原因。现有候选价里没有更低且达标的档位。"
        else:
            price = current_price if any(r["price"] == current_price and r["feasible"] for r in rows) else report["recommendation"]["price"]
            decision = (f"先维持 {price:g} 元，明天用同一时段作对照。" if price == current_price else "先核对现价是否达到贡献目标，再决定是否调整。")
        report["recommendation"].update(price=price,basis=decision)
        return f"{decision}\n你报了 {denom} 人试穿、{n} 人成交。按同一批顾客计算，试穿成交率是 {n/denom:.1%}。记录试穿人数、成交件数、顾客放弃原因和时段总贡献，再决定是否长期调整。"
    if "coupon" in p and (focus=="coupon" or "券" in text):
        c=p["coupon"]
        lines=[]
        for row in rows:
            gross=row["price"]
            paid=gross-c["amount"]
            base=paid if c.get("basis")=="net" else gross
            left=row["unit_contribution"]
            ok=row["feasible"]
            lines.append(f"{gross:g} 元这档{'达到' if ok else '未达到'}每件留 {p['min_unit_contribution']:g} 元的目标。买家实付 {paid:g} 元，商家承担券额 {merchant_share(c):g} 元，按 {base:g} 元计提平台费，每件留下 {left:.2f} 元。")
        return "\n".join(lines)+f"\n按这些条件，贡献底线对应的标价是 {sim['price_floor']:.2f} 元。"
    if re.search(r"怎么算|为什么|为啥|底线怎么",text) and not p.get("coupon"):
        return (f"先把进货 {p['unit_cost']:g} 元、每件其他费用 {p['other_variable_cost']:g} 元和目标贡献 "
                f"{p['min_unit_contribution']:g} 元相加，再除以（1 − {p['fee_rate_pct']:g}%）。"
                f"按逐件费用结算到分，最低标价是 {sim['price_floor']:.2f} 元。"
                + " ".join(f"按 {r['price']:g} 元卖，每件留下 {r['unit_contribution']:.2f} 元。" for r in rows))
    if p.get("batch_yield") and re.search(r"报损|损耗",text):
        batch = p["batch_yield"]
        amounts = "，".join(f"{row['price']:g} 元每件留下 {row['unit_contribution']:.2f} 元" for row in rows)
        chosen = report["recommendation"]["price"]
        verdict = f"建议试卖 {chosen:g} 元。" if chosen is not None else "现有档位都达不到目标。"
        return (f"{verdict}按做 {batch['produced']} 件、预计卖出 {batch['expected_sold']} 件计算，"
                f"每卖一件需负担材料 {p['unit_cost']:.2f} 元。再扣售出时的费用后，{amounts}。实际售出数量变动时要重算。")
    if p.get("usd_prices") and p.get("usd_rate"):
        return f"按你给的结算汇率 {p['usd_rate']:g}，报告中候选售价和单件贡献均已折算为人民币。"
    return ""
