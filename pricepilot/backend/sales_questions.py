"""Evaluate a merchant's volume assumptions separately from observed purchasing evidence."""
import re
from decimal import Decimal
from backend import store_dialogue as store

VOLUME_PAIR = re.compile(r"(?<![\d.负-])(\d{1,7}(?:\.\d{1,2})?)\s*(?:元|块)(?:时|的话|一件)?\s*(?:只|能|预计|约|大约|可以|可|可能|最多|能再)*\s*(?:卖出|售出|卖|销售)\s*(\d{1,7})\s*件")
WILLING = re.compile(r"(\d{1,7})\s*(?:个|位|名)?人(?:说|表示)?(?:愿意|想|有意)(?:按.{1,8}元)?(?:预约|预订|预定|购买|买)")
PAID = re.compile(r"(\d{1,7})\s*(?:个|位|名)?人(?:实际|真的|已|真正)?(?:付了钱|付了款|付款|支付|付费|买单|下单付款)")

def parse(text):
    text = store.normalize(text)
    willing, paid = WILLING.search(text), PAID.search(text)
    if willing and paid:
        return {"type":"purchase_evidence","willing":int(willing[1]),"paid":int(paid[1])}
    if re.search(r"如果|假如|假设|预计|估计|猜|情景|假定", text):
        pairs = [(float(price),int(count)) for price,count in VOLUME_PAIR.findall(text)]
        if len(pairs) >= 2 and all(price > 0 for price, _ in pairs):
            return {"type":"sales_scenario","pairs":pairs}
    return None

def evaluate(question, product, block):
    if question["type"]=="purchase_evidence":
        text=(f"{question['willing']} 人口头愿意，{question['paid']} 人实际付款。仅凭这次反馈，先维持现价，暂缓涨价。"
              "分别记录每个价格下看见报价的人数、预约人数、付费人数和退款。"
              "在可比时段交替试价，按每百名看到报价的顾客带来的实际总贡献比较。")
        return {**question,"title":"支付意愿与实际成交","text":text}
    label="店主假设的销量"
    pairs=question["pairs"]
    if block or any(product.get(key) is None for key in ("unit_cost","other_variable_cost","fee_rate_pct")):
        return {**question,"title":label,"text":"这组销量可作假设比较。每档总贡献＝售价对应的单件贡献 × 假设销量。目前成本或计费条件待核实，无法确定哪一档实际留下更多。"}
    results=[]
    lines=[]
    target=product.get("min_unit_contribution")
    for price,count in pairs:
        unit=store.contribution(product,price)
        total=unit*count
        meets=unit >= Decimal(str(target)) if target is not None else None
        results.append({"price":price,"units":count,"unit_contribution":float(unit),"total_contribution":float(total),"meets_unit_target":meets})
        line=f"{price:g} 元卖 {count} 件：每件 {unit:.2f} 元，总贡献 {total:.2f} 元"
        if meets is False:
            line+=f"，低于每件 {target:g} 元的目标"
        lines.append(line+"。")
    best=max(row["total_contribution"] for row in results)
    winners=[f"{row['price']:g} 元" for row in results if row["total_contribution"]==best]
    lines.append(("、".join(winners)+"档总贡献并列最高。" if len(winners)>1 else winners[0]+"档总贡献最高。")+"以上销量是你的假设，未扣固定开支。")
    return {"type":question["type"],"title":label,"rows":results,"text":"\n".join(lines)}
