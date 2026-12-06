"""Merchant decisions on observed facts, using the shared unit-economics engine."""
import re
from decimal import Decimal, ROUND_CEILING
from copy import deepcopy
from backend import store_dialogue as store
from backend.shop_questions import merchant_share, coupon_terms, blocking_question

PRICE = r"(\d{1,7}(?:\.\d{1,2})?)\s*(?:元|块)"
COUNT = r"(\d{1,7})"
BASE = re.compile(PRICE + r"(?:一件)?\s*(?:时|的话)?[，,\s]*(?:一天|每天|每日|昨天|日均)?\s*(?:能|可)?卖(?:出|了)?\s*" + COUNT + r"\s*[件个只条双套盒瓶杯袋本台]")
TARGET = re.compile(r"(?:降(?:价)?到|改为|改卖|换成|改到|改成|试卖|降至|降为)\s*" + PRICE)
EVEN = re.compile(r"(?:几|多少|多少件).{0,15}(?:一样|同样|相同|赚回|持平|追平|不亏|保本)|(?:持平|追平|一样多).{0,12}(?:几件|多少件)")
QUOTED = re.compile(COUNT + r"\s*(?:个|位|名)?人(?:说|表示|口头)(?:.{0,14}?)(?:会买|愿意买|要买|想买)")
DEPOSIT = re.compile(COUNT + r"\s*(?:个|位|名)?人(?:已|实际|真的|真)?(?:付了?|交了?|支付了?|下了?)(?:订金|定金)")
OBS = re.compile(PRICE + r"(?:这档|这一档|档|时)?[，,：:\s]*(?:有)?" + COUNT
                 + r"\s*(?:人|位|名)(?:看到|看过|进店|到店|接触|看价|访客)(?:报价)?[，,、：:\s]*"
                 + r"(?:(?:实际)?(?:成交|净售出|净成交|售出)(?:了)?(\d{1,7})件|(\d{1,7})(?:件成交|件售出|人付款|人实付|人成交|件))")
SIZE = re.compile(COUNT + r"\s*(?:个)?人(?:说|觉得|嫌|因为)?(?:尺码|码数|大小)(?:不合|不对|缺|不全|不适|不齐)")
EXPENSIVE = re.compile(COUNT + r"\s*(?:个)?人(?:说|觉得|嫌)(?:太)?贵")


RETURN_UNITS = re.compile(r"(?:退货|退回|退掉|退了|退)(?:了)?\s*(\d{1,7})\s*件|(\d{1,7})\s*件(?:已)?(?:退货|退回|退掉|退了)")
NO_RETURNS = re.compile(r"(?:没有|未发生|无|未有)退(?:货|款)|没退(?:货|款)?")
ILL_DEFINED_RETURNS = "退货记录还不能分到具体售价。请分别给两档扣除退货后的净售件数；退款金额不能直接换算成件数。"


def observed_trial(text):
    matches = list(OBS.finditer(text))
    if len(matches) < 2:
        return None
    rows, receipts, gross_units = [], [], []
    issue = ""
    if "退" in text[:matches[0].start()] or re.search(r"(?:两档|两组|一共|合计|总共|共计)[^。；;]{0,8}退", text):
        issue = ILL_DEFINED_RETURNS
    for index, match in enumerate(matches):
        price, visitors, first, last = match.groups()
        count = int(first or last)
        if float(price) <= 0:
            return None
        end = matches[index+1].start() if index+1 < len(matches) else len(text)
        tail = text[match.end():end]
        net = count
        receipt = ""
        if "退" in tail and re.search(PRICE + r"(?:那|这|一|的)*档", tail):
            issue = ILL_DEFINED_RETURNS
        if "净" in match[0]:
            receipt = f"净售 {net} 件（已扣退货）"
        elif "退" in tail:
            counts = list(RETURN_UNITS.finditer(tail))
            remainder = NO_RETURNS.sub("", RETURN_UNITS.sub("", tail))
            if len(counts) == 1 and "退" not in remainder:
                returned = int(counts[0][1] or counts[0][2])
                if returned > count:
                    issue = "退货件数超过这一档的成交件数，请核对是否属于同一批订单。"
                else:
                    net -= returned
                    receipt = f"成交 {count} 件，退 {returned} 件，净售 {net} 件"
            elif "退" in remainder or len(counts) > 1:
                issue = ILL_DEFINED_RETURNS
        gross_units.append(None if "净" in match[0] else count)
        receipts.append(receipt)
        rows.append((float(price), int(visitors), net))
    confirmed = re.search(r"条件相同|同等条件|可比时段|可比条件", text)
    uncertain = re.search(r"不可比|不同|缺货|断码|售罄|不确定", text)
    buyers = re.search(r"人(?:实付|付款|成交)", text) and not re.search(r"每人(?:一|1)件|(?:一|1)人(?:一|1)件", text)
    simulated = re.search(r"模拟|假设|假如|预估|预计|预测|口头意愿|假定|举例", text)
    return dict(type="observed_trial", rows=rows, receipts=receipts, gross_units=gross_units, comparable=bool(confirmed and not uncertain),
                buyers_only=bool(buyers), simulated=bool(simulated), issue=issue)


def revise_trial(text, prior):
    if prior.get("type") != "observed_trial" or prior.get("issue") or "gross_units" not in prior:
        return None
    corrected = store.normalize(text)
    price = re.search(PRICE + r"(?:的|那|这|一|档|价|位|这组|那组)*", corrected)
    if not price or len(re.findall(PRICE, corrected)) != 1:
        return None
    returned = RETURN_UNITS.search(corrected[price.end():])
    net = re.search(r"净(?:售出|成交|售)\s*(\d{1,7})件", corrected[price.end():])
    if not (returned or net) or re.search(r"如果|假如|假设|预计|\?|？|再退|又退|另外退|另退", corrected):
        return None
    q = {k:deepcopy(prior[k]) for k in ("type","rows","receipts","gross_units","comparable","buyers_only","simulated","issue")}
    for index, (p, visits, _) in enumerate(q["rows"]):
        if p != float(price[1]):
            continue
        gross = q["gross_units"][index]
        if net:
            count = int(net[1])
            receipt = f"净售 {count} 件（已扣退货）"
        elif gross is None:
            q["issue"] = "原记录已经是净售件数，请直接给这一档更新后的净售件数，以免重复扣退货。"
            return q
        else:
            refunds = int(returned[1] or returned[2])
            count = gross - refunds
            receipt = f"成交 {gross} 件，退 {refunds} 件，净售 {count} 件"
        if count < 0 or (gross is not None and count > gross):
            q["issue"] = "件数与原成交记录不符，请核对同一批订单。"
        else:
            q["rows"][index] = (p, visits, count)
            q["receipts"][index] = receipt
        return q
    return None


def parse(text):
    text = store.normalize(text)
    base, target = BASE.search(text), TARGET.search(text)
    if base and target and EVEN.search(text) and min(float(base[1]), float(target[1])) > 0:
        return dict(type="volume_threshold", old=float(base[1]), units=int(base[2]), new=float(target[1]))
    trial = observed_trial(text)
    if trial:
        return trial
    promised, booked = QUOTED.search(text), DEPOSIT.search(text)
    if promised and booked:
        return dict(type="stock_intent", willing=int(promised[1]), deposits=int(booked[1]))
    size, expensive = SIZE.search(text), EXPENSIVE.search(text)
    if size and expensive and re.search(r"降|调价|怎么办|怎么做", text):
        return dict(type="fit_feedback", size=int(size[1]), expensive=int(expensive[1]),
                    proposed=float(target[1]) if target else None)
    return None


def result(question, title, text, **values):
    return {**question, **values, "title": title, "text": text}


def evaluate(q, p, block):
    if q["type"] == "stock_intent":
        return result(q, "备货与预约",
            f"先别按 {q['willing']} 单备货。{q['willing']} 人口头说会买，{q['deposits']} 人付了订金；付订金也可能取消。"
            "明天先核对订金对应的尺码、件数和交货时间，逐单确认是否要货。其余按同一售价开放预订，"
            "分别记订金、尾款和取消。先覆盖已确认且供应商能按期交付的订单，再按实付缺口补货。")
    if q["type"] == "fit_feedback":
        current = p.get("reference_price")
        hold = f"先维持 {current:g} 元" if current else "先维持现价"
        tried, paid = p.get("tryons"), p.get("purchases")
        conversion = (f"{tried} 人试穿、{paid} 人买，试穿成交率 {paid/tried:.0%}。"
                      if tried and paid is not None and 0 <= paid <= tried else "")
        trial = f"{q['proposed']:g} 元" if q["proposed"] else "低一档"
        if tried is not None and (paid is not None and paid > tried or max(q["size"], q["expensive"]) > tried):
            return result(q, "明天的调价决定", "反馈人数超过同批试穿人数，请先核对这些数字是否来自同一批顾客。")
        action = ("明天先记下缺的是哪些尺码。尺码齐了还有顾客嫌贵，再拿同款在可比时段小范围试 " + trial
                  if q["size"] >= q["expensive"] else
                  "嫌贵的人更多。先核对候选价能否覆盖成本，再在尺码齐全、客流相近的时段小范围试 " + trial)
        return result(q, "明天的调价决定",
            f"{hold}。{conversion}{q['size']} 人说尺码不合，{q['expensive']} 人嫌贵。{action}。"
            "记录看到报价的人数、实际成交件数和退货。若低价每百名顾客留下的钱没有增加，恢复原价。")
    if q["type"] == "observed_trial" and q.get("issue"):
        return result(q, "核对试卖记录", q["issue"])
    missing = [label for k, label in (("unit_cost","进价"), ("other_variable_cost","包装运费"), ("fee_rate_pct","抽成"))
               if p.get(k) is None]
    if block or missing:
        why = block[1] if block else "待核实：" + "、".join(missing) + "。"
        if q["type"] == "volume_threshold":
            return result(q, "降价销量门槛", "暂时不能确定件数。"+why+
                          "同等收益所需件数＝原档总贡献 ÷ 新档单件贡献，向上取整。")
        return result(q, "实付试卖复盘", "暂时不能确定哪档每百位顾客留下更多。"+why)
    if q["type"] == "observed_trial":
        if q.get("buyers_only"):
            return result(q, "实付试卖复盘", "你给的是付款人数。每人可能买多件，请给各档净成交件数，或确认每人一件，再比较每百人贡献。")
        rows, lines = [], []
        for index, (price, visits, sales) in enumerate(q["rows"]):
            if not visits:
                return result(q, "实付试卖复盘", "有一档接触人数为零，先补同批次的实际客流，再比较每百人贡献。")
            if p.get("coupon", {}).get("amount", 0) > price:
                return result(q, "实付试卖复盘", "试卖标价低于券额，请核实适用商品和实际成交价。")
            per100 = store.contribution(p, price) * sales * 100 / visits
            metric = Decimal(sales) / visits if p.get("goal") == "orders" else per100
            rows.append((price, metric, store.contribution(p, price)))
            receipt = q.get("receipts", [])[index] if q.get("receipts") else ""
            receipt = receipt or f"售出 {sales} 件"
            lines.append(f"{price:g} 元档：{visits} 人看到，{receipt}，每百人贡献 {per100:.2f} 元。")
        if any(q.get("receipts", [])):
            lines.append("按净售件数估算，未扣退货运费、无法退回的手续费或货损。")
        if q.get("simulated"):
            return result(q, "模拟试卖测算", "以下含假设数据，仅作试算。\n" + "\n".join(lines)
                          + "\n等两档都有实际客流和净售件数后，再决定是否调价。")
        trial_price = None
        if not q["comparable"]:
            decision = "先维持现价。请核实时段、渠道、尺码库存和活动条件是否可比，再按同样条件复测。"
        elif any(visits < 100 or sales < 5 for _, visits, sales in q["rows"]):
            decision = "先保留现价、继续记录。沿用原型的试卖提醒线：每档先积累 100 位访客和 5 件成交。达到它也不能证明价格导致了差异。"
        else:
            viable = [r for r in rows if r[2] > 0 and r[2] >= (p.get("min_unit_contribution") or 0)]
            ranked = sorted(viable, key=lambda row: row[1], reverse=True)
            label = "每百人售出件数" if p.get("goal") == "orders" else "每百人贡献"
            if ranked and (len(ranked) == 1 or ranked[0][1] > ranked[1][1]):
                trial_price = ranked[0][0]
                decision = f"在可行档位中，这批记录里 {ranked[0][0]:g} 元档的{label}较高，可小批复测；若下一轮优势消失，就保留原价。"
            else:
                decision = "没有单独领先且贡献为正的可行档位，暂缓改价。"
        return result(q, "实付试卖复盘", "\n".join(lines+[decision]), trial_price=trial_price)
    old, new, units = q["old"], q["new"], q["units"]
    if p.get("coupon", {}).get("amount", 0) > min(old, new):
        return result(q, "降价销量门槛", "试算标价低于券额，请先核实用券条件。")
    old_unit, new_unit = store.contribution(p, old), store.contribution(p, new)
    target = old_unit * units
    if target <= 0:
        return result(q, "降价销量门槛", f"原档总贡献为 {target:.2f} 元，没有正收益可以作为追平目标。先核对成本和试卖目标。")
    if new_unit <= 0:
        return result(q, "降价销量门槛", f"{new:g} 元每件贡献 {new_unit:.2f} 元，卖再多也追不回原档的 {target:.2f} 元。建议保留原价。")
    threshold = int((target / new_unit).to_integral_value(rounding=ROUND_CEILING))
    lead = f"建议先维持 {old:g} 元。" if new < old and threshold > units else ""
    text = (lead + f"按 {old:g} 元卖，每件留 {old_unit:.2f} 元，一天卖 {units} 件共留 {target:.2f} 元，房租另算。"
            f"改卖 {new:g} 元，每件留 {new_unit:.2f} 元，一天至少卖 {threshold} 件才能追平。")
    if threshold > units:
        text += f"这比现在每天多 {threshold-units} 件。"
    if p.get("quantity") is not None and p["quantity"] < threshold:
        text += f"当前只登记了 {p['quantity']} 件库存，还达不到这个门槛。"
    calculation = (f"原价每天留下 {old_unit:.2f} × {units} = {target:.2f} 元。"
                   f"用 {target:.2f} 除以新价每件留下的 {new_unit:.2f}，向上取整为 {threshold} 件。两档均未扣房租等固定开支。")
    return result(q, "降价销量门槛", text, required_units=threshold, calculation=calculation)


def hypothetical_coupon(text, has_coupon):
    """Keep a what-if separate from the store's retained settlement terms."""
    if not (has_coupon or "券" in text):
        return None
    match = re.search(r"(?:如果|要是|假如|假设)(?:改成|换成|改为|换作|是)?"
                      r"(?:由)?(?:店里|本店|商家|平台|我们|我)(?:自己|全额)?(?:出|承担|补贴)", text)
    if match:
        return text[:match.start()], text[match.start():]
    return None


def coupon_comparison(p, report, alternative):
    other = deepcopy(p)
    coupon_terms(other, store.normalize(alternative))
    block = blocking_question(other)
    if block or not other.get("coupon"):
        return block[1] if block else ""
    alternative_text = coupon_amounts(other)
    if not alternative_text:
        return ""
    original = coupon_amounts(p) if p.get("coupon") and not blocking_question(p) else ""
    text = ("原约定：" + original + "\n" if original else "") + "换一种承担方式试算：" + alternative_text
    report["business_answer"] = dict(type="coupon_comparison", title="两种用券约定", text=text)
    return text


def coupon_amounts(p):
    """Answer settlement when a margin target is optional but cash terms are known."""
    coupon = p["coupon"]
    prices = p.get("candidate_prices") or ([p["reference_price"]] if p.get("reference_price") else [])
    if not prices or any(p.get(k) is None for k in ("unit_cost","other_variable_cost","fee_rate_pct")):
        return ""
    lines = []
    for price in prices:
        paid = Decimal(str(price)) - Decimal(str(coupon["amount"]))
        share = Decimal(str(merchant_share(coupon)))
        credit = Decimal(str(coupon["amount"])) - share
        unit = store.contribution(p, price)
        lines.append(f"标价 {price:g} 元，顾客实付 {paid:g} 元，平台补 {credit:g} 元，店里承担 {share:g} 元，每件留下 {unit:.2f} 元。")
    return "\n".join(lines)
