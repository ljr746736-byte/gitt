"""Evidence from one garment; all amounts are CNY per piece unless stated."""
from decimal import Decimal, InvalidOperation
from backend import trial_periods


def amount(value, label, *, optional=False, integer=False):
    if value is None or value == "":
        if optional:
            return None
        raise ValueError("请填写" + label)
    try:
        value = Decimal(str(value))
    except InvalidOperation:
        raise ValueError(label + "需要有效数字") from None
    if not value.is_finite() or not 0 <= value <= 100_000_000 or value != round(value,2):
        raise ValueError(label + "须为非负金额，最多两位小数")
    if integer and value != int(value):
        raise ValueError(label + "须为整数")
    return value


def short(value, size=120):
    return value.strip()[:size] if isinstance(value, str) else ""


def quote(row, product_id=None, simulated=False):
    price = amount(row.get("listing_price_yuan"), "公开标价", optional=True)
    shipping = amount(row.get("shipping_yuan"), "单件运费", optional=True)
    source = short(row.get("source") or row.get("source_name") or row.get("url"))
    match = row.get("match_type")
    kind = row.get("price_type")
    reason = short(row.get("exclusion_reason"))
    if product_id and row.get("product_id") and product_id != row["product_id"]:
        reason = "商品编号不同"
    elif row.get("currency", "CNY") != "CNY" or row.get("quantity_unit", "件") != "件":
        reason = "币种或销售单位不一致"
    elif simulated or row.get("is_simulated", False) is not False:
        reason = "模拟报价"
    elif not reason:
        if not source or not row.get("reviewed_at"):
            reason = "缺少来源或尚未核对"
        elif match != "exact":
            reason = "相似款，仅供观察" if match == "similar" else "同款同规格尚未确认"
        elif kind != "public" or short(row.get("conditions")):
            reason = "会员、优惠条件或普通单买价待核对"
        elif price is None or price <= 0 or shipping is None:
            reason = "单件普通售价或运费待确认"
    member = amount(row.get("member_price_yuan"), "会员价", optional=True)
    total = price + shipping if price is not None and shipping is not None else None
    return {"source":source or "未提供来源","price":float(price) if price is not None else None,
            "member":float(member) if member is not None else None,
            "total":float(total) if total is not None else None, "reason":reason,
            "observed_at":short(row.get("observed_at") or row.get("reviewed_at"),32),
            "excerpt":short(row.get("excerpt"),220), "match":short(match), "condition":short(row.get("conditions")), "url":short(row.get("url"),500)}


def sale(row, product_id=None, simulated=False):
    units = amount(row.get("units_sold"), "售出件数", optional=True, integer=True)
    price = amount(row.get("actual_unit_price_yuan"), "销售单价", optional=True)
    discount = amount(row.get("discount_total_yuan"), "商家让利金额", optional=True)
    refunds = amount(row.get("refund_total_yuan"), "退款金额", optional=True)
    net = amount(row.get("net_revenue_yuan"), "销售实收", optional=True)
    # Li's variable_cost_total_yuan already includes fees. Refund amount is not a unit count.
    cost = amount(row.get("variable_cost_total_yuan"), "整笔变动成本", optional=True)
    reason = ""
    if product_id and row.get("product_id") and product_id != row["product_id"]:
        reason = "商品编号不同"
    elif row.get("currency", "CNY") != "CNY" or row.get("quantity_unit", "件") != "件":
        reason = "币种或销售单位不一致"
    elif simulated or row.get("is_simulated", False) is not False:
        reason = "模拟收款记录"
    elif None in (units,price,discount,refunds,net):
        reason = "单价、件数、折扣、退款或实收尚未填写"
    elif price * units - discount - refunds != net:
        reason = f"账目不符，应收 {price * units - discount - refunds:.2f} 元，登记实收 {net:.2f} 元"
    normalized = {"source":short(row.get("source") or row.get("store")) or "门店记录",
            "date":short(row.get("date") or row.get("business_date"),32),"units":int(units) if units is not None else None,
            "net":float(net) if net is not None else None, "price":float(price) if price is not None else None,
            "contribution":float(net-cost) if not reason and cost is not None else None, "reason":reason}
    period = trial_periods.period_fields(row, normalized)
    if period:
        normalized["trial_period"] = period
    return normalized


def import_records(payload, product_id, simulated):
    result = {}
    for key, name, processor in (("quotes","MarketQuote",quote),("sales","SalesObservation",sale)):
        rows = payload.get(name,payload.get({"quotes":"market_quotes","sales":"sales_observations"}[key],[]))
        if not isinstance(rows,list) or len(rows)>500 or any(not isinstance(row,dict) for row in rows):
            raise ValueError(name+" 需要不超过 500 行的商品记录")
        result[key] = [processor(row,product_id,simulated) for row in rows]
    return result


def summarize(evidence):
    imported = evidence.get("imported_retail", {})
    manual = evidence.get("shop_records", {})
    quotes = imported.get("quotes", []) + manual.get("quotes", [])
    sales = imported.get("sales", []) + manual.get("sales", [])
    # Use distinct price levels to avoid weighting duplicated marketplace listings.
    levels = sorted({q["total"] for q in quotes if not q["reason"]})
    ref = levels[(len(levels)-1)//2] if levels else None
    verified = [s for s in sales if not s["reason"]]
    total = sum((Decimal(str(s["net"])) for s in verified),Decimal(0))
    return dict(quotes=quotes, sales=sales, reference=ref, verified=len(verified), receipts=float(total))


def describe(summary):
    reference = summary["reference"]
    lines = []
    if summary["quotes"]:
        included = sum(not q["reason"] for q in summary["quotes"])
        lines.append(f"核对 {len(summary['quotes'])} 条报价。"
                     + (f"{included} 条同款普通含运报价可比，中间偏低一档为 {reference:g} 元。"
                        if reference is not None else "暂无已核对的同款普通含运价。"))
    if summary["sales"]:
        lines.append(f"已对平 {summary['verified']}/{len(summary['sales'])} 笔，核对通过的实收共 {summary['receipts']:.2f} 元。")
    return " ".join(lines)


def add_manual(evidence, body):
    kind = body.get("kind")
    if kind not in ("quote","sale") or not isinstance(body.get("record"),dict):
        raise ValueError("请选择报价或销售记录")
    record = dict(body["record"])
    if not short(record.get("source")):
        raise ValueError("请填写来源，例如门店收银台或商品页面")
    if kind == "quote":
        from backend.field_evidence import timestamp
        record["reviewed_at"] = timestamp()
    normalized = (quote if kind=="quote" else sale)(record, simulated=evidence.get("team_import",{}).get("is_simulated",False))
    if kind=="sale" and normalized["reason"] and normalized["reason"] != "模拟收款记录":
        raise ValueError(normalized["reason"])
    group = "quotes" if kind=="quote" else "sales"
    items = evidence.setdefault("shop_records",{}).setdefault(group,[])
    import uuid
    try:
        receipt_id = str(uuid.UUID(body.get("entry_id","")))
    except (ValueError,TypeError,AttributeError):
        raise ValueError("请重新打开录入窗口") from None
    if any(item.get("entry_id")==receipt_id for item in items):
        return "这条记录已保存"
    if len(items)>=500:
        raise ValueError("本商品手工记录已达 500 条")
    items.append({**normalized, "entry_id":receipt_id})
    return "已保存可比报价" if kind=="quote" and not normalized["reason"] else "已记录待核报价" if kind=="quote" else "已保存销售记录"


def quote_details(quotes, limit=4):
    rows = []
    for q in quotes[:limit]:
        parts = [q["source"], q.get("observed_at") or "日期待核"]
        if q["price"] is not None:
            parts.append(f"标价 {q['price']:g} 元")
        if q["member"] is not None:
            parts.append(f"会员价 {q['member']:g} 元")
        if q.get("condition"):
            parts.append(q["condition"])
        if q.get("total") is not None:
            parts.append(f"普通标价加运费 {q['total']:g} 元")
        parts.append(q["reason"] or "已核对同款普通含运价")
        rows.append(" · ".join(parts))
    if len(quotes) > limit:
        rows.append(f"共 {len(quotes)} 条，商品报价中可查看全部。")
    return "\n".join(rows)
