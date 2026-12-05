"""Validate the merchant's cash, economic cost and revenue mix before calculating."""
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from math import ceil
import re

from backend.team_portfolio import calculate_product_portfolio


def requested(text):
    return bool(re.search(r"(整店|全店|门店|店[里铺]|几款|多款|多商品|多SKU|全月|每月).{0,22}(保本|不亏|盈亏平衡)|(保本|盈亏平衡).{0,10}(营业额|销售额|整店)", text, re.I))


_NUM = r"(-?\d+(?:\.\d+)?)"
_FIXED = r"(?:固定(?:现金)?(?:支出|成本|开销)|固定开支)(?:合计|总计)?\s*(?:改为|改成|调整到|是|为|[:：])?\s*" + _NUM
_PRICE_ROW = re.compile(r"(?:^|[，,；;。！？?!\n、：:])\s*([\w\-]{1,20}?)\s*(?:每件)?(?:售价|卖价|卖)\s*" + _NUM)
def from_message(text, saved):
    """Only compute from explicitly labeled numbers; keep partial inputs editable."""
    fixed = re.search(_FIXED,text)
    matches = list(_PRICE_ROW.finditer(text))
    if not matches and not fixed:
        return None, False
    if fixed and not matches and saved and re.fullmatch(
        r"(?:请|把|将|整店|我店|每月|一个月|的|\s)*"+_FIXED+
        r"\s*元?[，,。 ]*(?:其[他余]不变[，,。 ]*)?(?:再算(?:一次)?(?:整店)?(?:保本(?:线|营业额)?)?)?[？?。 ]*",text):
        return {**saved["inputs"], "fixed":fixed[1]}, True
    draft = {"fixed":fixed[1] if fixed else "", "rows":[]}
    modes = []
    for n, match in enumerate(matches):
        part = text[match.end(): matches[n+1].start() if n+1<len(matches) else len(text)]
        row = {"name":match[1], "price":match[2]}
        for key,expr in (("cost",r"(?:整件|变动)?成本"),("fee",r"(?:费率|手续费率|抽成)")):
            item = re.search(expr+r"\s*(?:为|是|[:：])?\s*"+_NUM,part)
            if item: row[key]=item[1]
        share = re.search(r"(?:营业额占比|占比|占)\s*"+_NUM+r"\s*[%％]",part)
        actual = re.search(r"(?:月销售额|月营业额|营业额)\s*(?:为|是|[:：])?\s*"+_NUM,part)
        months = re.findall(r"(?:(\d{4})[年/-])?(1[0-2]|0?[1-9])月",part)
        if months:
            year, month = months[-1]
            row["month"] = (year+"-" if year else "")+month.zfill(2)
        if share or actual:
            row["mix"]=(share or actual)[1]
            modes.append("estimated" if share else "observed")
        draft["rows"].append(row)
    mixed = len(set(modes))>1
    draft["basis"]=modes[0] if modes and not mixed else "observed"
    if mixed:
        for row in draft["rows"]:row.pop("mix",None)
    if not draft["rows"]:draft["rows"]=[{}]
    complete = (fixed is not None and not mixed and all({"name","price","cost","fee","mix"}<=row.keys() for row in draft["rows"]))
    return draft, complete


def number(value, label, *, optional=False):
    if optional and value in (None, ""):
        return None
    try:
        amount = Decimal(str(value))
    except (ValueError, InvalidOperation):
        raise ValueError(f"请填写{label}，确认没有可填 0。") from None
    if not amount.is_finite() or not 0 <= amount <= 1_000_000_000:
        raise ValueError(f"{label}超出范围")
    return float(amount)


def evaluate(data):
    fixed = number(data.get("fixed"), "每月固定现金支出")
    labor = number(data.get("labor"), "老板劳动价值", optional=True)
    depreciation = number(data.get("depreciation"), "每月折旧", optional=True)
    mode, rows = data.get("basis"), data.get("rows")
    if mode not in ("observed", "estimated") or not isinstance(rows, list) or not 1 <= len(rows) <= 40:
        raise ValueError("请选择收入来源并填写 1 至 40 款商品")
    periods = {row.get("month") for row in rows if isinstance(row,dict) and row.get("month")}
    if mode == "observed" and len(periods) > 1:
        raise ValueError("商品营业额来自不同月份，请选同一个月再计算。")
    products = []
    rates_and_weights = []
    names = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("请检查商品行")
        name = str(row.get("name") or "").strip()
        if not name or len(name) > 80 or name in names:
            raise ValueError("请给每款商品填写不同的名称或款号")
        names.add(name)
        fee = number(row.get("fee"), f"{name}的手续费率")
        cost = number(row.get("cost"), f"{name}的整件变动成本")
        price = number(row.get("price"), f"{name}的售价")
        mix = number(row.get("mix"), f"{name}的同月营业额或估计占比")
        product = dict(name=name, average_selling_price=price, sales_fee_rate=fee/100, unit_variable_costs={"other":cost})
        product["monthly_revenue" if mode == "observed" else "revenue_share"] = mix if mode == "observed" else mix/100
        products.append(product)
        if price <= 0 or fee >= 100:
            raise ValueError(f"{name}售价须大于 0，费率须小于 100%")
        # Use exact rational weights for the displayed cent boundary.
        exact_price, exact_cost, exact_fee, weight = (Fraction(str(row[k])) for k in ("price","cost","fee","mix"))
        rates_and_weights.append((1-exact_fee/100-exact_cost/exact_price,weight))
    if mode == "observed" and not any(x["monthly_revenue"] for x in products):
        raise ValueError("本月营业额合计为零。若要试算，请选择估计占比。")
    if mode == "estimated" and abs(sum(Decimal(str(r["mix"])) for r in rows)-100) > Decimal("0.001"):
        raise ValueError("各款估计营业额占比加起来须为 100%")
    # The upstream function expects both costs. Never expose an economic target with missing inputs.
    both = labor is not None and depreciation is not None
    result = calculate_product_portfolio(
        {"monthly_fixed_cash_cost_total":fixed,"monthly_economic_fixed_cost":fixed+(labor or 0)+(depreciation or 0)}, products)
    total_weight = sum(w for _,w in rates_and_weights)
    rate = sum(r*w for r,w in rates_and_weights) / total_weight
    cash_target = None
    label = "同一个月的实际营业额" if mode == "observed" else "店主估计的营业额占比"
    if rate <= 0:
        lines = ["按这个销售组合，卖得更多也无法覆盖正的固定支出。" if fixed else "当前组合没有正贡献，增加销量不会带来正贡献。"]
    else:
        def target(expenses):
            return Decimal(ceil(expenses*100/rate))/100
        cash_expenses = Fraction(str(data["fixed"]))
        cash_target = target(cash_expenses)
        lines = [f"按当前销售组合，每月营业额要达到 {cash_target:,.2f} 元，才能覆盖固定现金支出。"]
        if both:
            economic_target = target(cash_expenses+Fraction(str(data["labor"]))+Fraction(str(data["depreciation"])))
            lines.append(f"再计入老板劳动和折旧，每月要达到 {economic_target:,.2f} 元。")
        if mode == "observed":
            delta = sum(Decimal(str(r["mix"])) for r in rows) - cash_target
            lines.append(f"这个月实际营业额{('高于' if delta >= 0 else '距')}现金保本线 {abs(delta):,.2f} 元。")
    lines.append(f"按{label}计算，加权贡献率 {float(rate):.2%}。")
    for row in result["products"]:
        amount = row["unit_contribution"]
        lines.append(f"{row['name']}每件{'亏' if amount < 0 else '留下'} {abs(amount):.2f} 元，占营业额 {row['revenue_share']:.1%}。")
    if not both:
        lines.append("经济保本线待补齐老板劳动价值和折旧后计算。")
    return "\n".join(lines), {"cash_target":format(cash_target,",.2f") if cash_target is not None else None,
             "weighted_margin":format(float(rate),".2%"), "basis":"实绩" if mode=="observed" else "估计"}


def calculate(data):
    return evaluate(data)[0]


def import_product(payload):
    """Return an editable row with verified revenue subtotals indexed by calendar month."""
    from backend import team_contract
    preview = team_contract.preview(payload)
    fields, basis = preview["fields"], preview.get("cost_basis")
    cost = None
    if basis and not basis["conflict"]:
        cost = basis["stated"]
    elif not basis and fields.get("unit_cost") is not None and fields.get("other_variable_cost") is not None:
        cost = fields["unit_cost"] + fields["other_variable_cost"]
    plan = payload.get("TrialPlan") or {}
    if not isinstance(plan, dict):
        raise ValueError("试卖方案格式有误，请重新导出商品。")
    price = plan.get("adopted_price_yuan")
    months = {}
    for sale in preview["retail"]["sales"]:
        if sale["reason"] or not re.fullmatch(r"\d{4}-(?:0[1-9]|1[0-2])-\d{2}.*", sale["date"]):
            continue
        month = sale["date"][:7]
        months[month] = months.get(month, Decimal(0)) + Decimal(str(sale["net"]))
    return {"name":fields.get("name"), "price":price, "cost":float(cost) if cost is not None else None,
            "fee":fields.get("fee_rate_pct"), "months":{k:str(v) for k,v in months.items()},
            "cost_conflict":bool(basis and basis["conflict"])}
