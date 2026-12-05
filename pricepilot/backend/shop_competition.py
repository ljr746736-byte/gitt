"""Single-SKU segmented choice scenario for comparable ordinary sale prices."""
import math
from backend import store_dialogue
from backend.retail_evidence import amount


def positive(value, name):
    price = amount(value, name)
    if price <= 0:
        raise ValueError(name + "需大于零")
    return float(price)


def evaluate(product, data):
    if not product.get("name"):
        raise ValueError("请先录入当前商品")
    if product.get("coupon", {}).get("amount"):
        raise ValueError("当前商品有优惠券。请在相同优惠条件下比较实付价，此处仅试算普通单买价。")
    reference = positive(data.get("reference"), "两家同价时的参照价")
    competitor = positive(data.get("competitor"), "对手普通含运价")
    prices = data.get("prices")
    if not isinstance(prices, list) or not 2 <= len(prices) <= 8:
        raise ValueError("请填写至少两档、最多八档本店售价")
    prices = sorted(set(positive(p, "候选价") for p in prices))
    if len(prices) < 2:
        raise ValueError("请填写两个不同的候选价")
    stock = amount(data.get("stock"), "可售库存", optional=True, integer=True)
    groups = data.get("groups")
    if not isinstance(groups, list) or not 1 <= len(groups) <= 4:
        raise ValueError("请填一至四组顾客假设")
    segments = []
    for group in groups:
        if not isinstance(group, dict):
            raise ValueError("请填写每组顾客的选择人数")
        counts = [int(amount(group.get(k), "选择人数", integer=True)) for k in ("own","peer","outside")]
        if not counts[0] or not counts[2] or sum(counts)>100000:
            raise ValueError("每组需至少一人选本店、一人不买，人数合计不能超过十万")
        segments.append((counts, positive(group.get("half"), "本店相对不买的选择比减半时的加价")))
    cost_known = all(product.get(k) is not None for k in ("unit_cost","other_variable_cost","fee_rate_pct"))
    rows = []
    for price in prices:
        demand = 0.0
        for counts, half in segments:
            alternatives = (price, competitor, reference)
            log_weights = [math.log(n)-math.log(2)*(p-reference)/half if n else -math.inf
                           for n,p in zip(counts, alternatives)]
            peak = max(log_weights)
            weights = [math.exp(w-peak) for w in log_weights]
            demand += sum(counts)*weights[0]/sum(weights)
        sold = min(demand, float(stock)) if stock is not None else demand
        unit = store_dialogue.contribution(product,price) if cost_known else None
        rows.append(dict(price=price, units=round(sold,2), contribution=round(float(unit)*sold,2) if unit is not None else None))
    heading = "假设试算 · " + str(product["name"]) + "。在两家都卖 %g 元时填写各人群的选择人数，对手现价 %g 元。" % (reference, competitor)
    stock_note = "未填库存，件数按潜在需求展示。" if stock is None else f"本轮最多可售 {int(stock)} 件。"
    lines = [heading,stock_note]
    for row in rows:
        line = "本店 %g 元，约 %.2f 件" % (row["price"],row["units"])
        if row["contribution"] is not None:
            line += "，合计贡献 %.2f 元" % row["contribution"]
        lines.append(line+"。")
    if not cost_known:
        lines.append("进价、逐件费用或抽成待补，暂无法比较贡献。")
    lines.append("顾客偏好和价格敏感度由店主假设。用同款同渠道的实付、退货和客流复测后，再决定是否调价。")
    return dict(type="competition",title="与另一家店竞争时，两档售价会怎样？",text="\n".join(lines),rows=rows,assumptions=data)
