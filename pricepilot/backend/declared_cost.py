"""Record a per-item aggregate separately from a purchase price."""
import re

from backend import dialogue_state as fields, store_dialogue as store

AMOUNT = r"\s*(?:是|为|共计|合计|[:：])?\s*[¥￥]?\s*(\d+(?:\.\d{1,2})?)(?![\d.])"
TOTAL = re.compile(r"(?:每|单|一)(?:件|条|个|盒|瓶|包|套|双|台|本|支|份)(?:的)?(?:总成本|综合成本|全部成本)" + AMOUNT)
FEE = r"(?:平台费|(?:平台|渠道)?(?:抽成|佣金|手续费))"
EXCLUDED = r"(?:不包含|不包括|未包含|未包括|未含|不含|没含|没算|未计入|不计入|另扣)"
INCLUDED = r"(?:包含|包括|含|计入|算在)"
EXTRA = r"(?:包装费?|运费|物流费?)"
BEFORE_FEE = re.compile(EXCLUDED + r"(?:了)?" + FEE + "|" + FEE + r"(?:另(?:计|扣|算|付)|除外|前)")
WITH_FEE = re.compile(INCLUDED + r"(?:了)?" + FEE + "|" + FEE + r"(?:也)?(?:已含|含在(?:里面|内)|算在里面)")
ZERO_FEE = re.compile(r"(?:没有|无)(?:平台|渠道)?(?:抽成|佣金|手续费)|抽成\s*(?:是|为)?\s*0\s*%")
PRE_FEE_TOTAL = re.compile(r"(?:扣除)?(?:平台费|抽成|佣金)(?:之)?前(?:的)?(?:每件|整件|单件|每条)?(?:总成本|成本|合计)" + AMOUNT)
QUALIFIED_PURCHASE = re.compile(r"(?:拿货价|进货价|进价)\s*(?:是|为|改成|改为)?\s*\d")
JUST_PURCHASE = re.compile(r"(?<!不)(?<!没)(?:只是|就是|仅是|只有|是|只算|按)(?:拿货价|进货价|进价)")


def previous_declaration(product):
    if product.get("declared_unit_total"):
        return product["declared_unit_total"]
    quote = product.get("_quotes", {}).get("unit_cost", "")
    total = TOTAL.search(quote)
    if total and product.get("unit_cost") == float(total[1]) and not QUALIFIED_PURCHASE.search(quote):
        return {"amount": float(total[1]), "scope": "pending"}
    return None


def update(product, previous, text):
    total = TOTAL.search(text)
    previous_total = previous_declaration(previous)
    if not total and not previous_total:
        return False
    # Only interpret assertions as clarifications, not an owner's question about a fee.
    statements = [part.strip() for part in re.split(r"[。；;，,]", text)
                  if not re.search(r"[？?]|是否|含不含|包不包括|含.*吗\s*$", part)]
    facts = "，".join(statements)
    total = TOTAL.search(facts)
    if not total and not previous_total:
        return False
    if not total and (QUALIFIED_PURCHASE.search(facts) or JUST_PURCHASE.search(facts)
                      or facts.strip() in ("进价", "进货价", "拿货价")):
        if not QUALIFIED_PURCHASE.search(facts):
            store.assign(product, "unit_cost", previous_total["amount"], "user_input", facts)
        if product.get("_sources", {}).get("other_variable_cost") == "included_in_total":
            fields.forget(product, "other_variable_cost")
        product.pop("declared_unit_total", None)
        return True

    declared = {"amount": float(total[1]), "scope": "pending"} if total else dict(previous_total)
    if declared["amount"] > 10000000:
        return False
    before_fee_total = PRE_FEE_TOTAL.search(facts)
    if not before_fee_total and not total and previous_total.get("scope") == "with_fee":
        before_fee_total = re.fullmatch(AMOUNT + r"\s*元?[。.]?", facts.strip("， 。"))
    if before_fee_total and float(before_fee_total[1]) <= 10000000:
        declared = {"amount": float(before_fee_total[1]), "scope": "before_fee"}
    else:
        for part in statements:
            mentions_both = "包装" in part and ("运费" in part or "物流" in part)
            if mentions_both and re.search(EXCLUDED + ".*" + EXTRA + "|" + EXTRA + ".*(?:另算|另计|不含|未含)", part):
                declared["packed"] = False
            elif mentions_both and re.search(INCLUDED, part):
                declared["packed"] = True
            fee_followup = previous_total and previous_total.get("packed") and previous_total.get("fee_included") is None
            if BEFORE_FEE.search(part) or ZERO_FEE.search(part) or (fee_followup and part in ("另扣","另算","不含","不包含")):
                declared["fee_included"] = False
            elif WITH_FEE.search(part) or (fee_followup and part in ("也含","也含在里面","已含","包含","都含了")):
                declared["fee_included"] = True
        if declared.get("fee_included") is True:
            declared["scope"] = "with_fee"
        elif declared.get("packed") and declared.get("fee_included") is False:
            declared["scope"] = "before_fee"
        elif declared.get("packed") is False:
            declared["scope"] = "pending"

    changed = declared != previous.get("declared_unit_total")
    product["declared_unit_total"] = declared
    if changed and declared["scope"] == "before_fee":
        store.assign(product, "unit_cost", declared["amount"], "declared_pre_fee_total", text)
        store.assign(product, "other_variable_cost", 0, "included_in_total", text)
    elif declared["scope"] != "before_fee":
        sources = product.get("_sources", {})
        if sources.get("unit_cost") == "declared_pre_fee_total" or (
                product.get("unit_cost") == declared["amount"] and not QUALIFIED_PURCHASE.search(facts)):
            fields.forget(product, "unit_cost")
        if sources.get("other_variable_cost") == "included_in_total":
            fields.forget(product, "other_variable_cost")
    return changed


def prompt(product):
    declared = product["declared_unit_total"]
    first = f"已记下每件总成本 {declared['amount']:.2f} 元。"
    if declared["scope"] == "with_fee":
        return first + "这笔钱已含平台费，换售价时平台费可能会变。抽成前每件进货、包装和运费合计是多少元？"
    if declared.get("packed") is False:
        return first + "你说包装和运费另付。若这笔钱只是进货价，可以回复“只是进货价，包装和运费合计 X 元”。"
    if declared.get("packed"):
        return first + "包装和运费已经算在里面了。平台抽成也含在里面，还是按售价另扣？"
    identity = product.get("name") or "商品"
    return (f"{identity}每件总成本 {declared['amount']:.2f} 元。如果它已含卖出一件的所有逐件费用，"
            f"卖 {declared['amount']:.2f} 元刚好收回这笔成本。你报的成本包括哪些费用？"
            "例如“只是进货价”或“已含包装和运费，平台抽成另算”。")
