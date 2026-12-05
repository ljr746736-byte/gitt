"""Translate a single garment and its chosen cost record into confirmed store inputs."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from backend import dialogue_state, field_evidence, retail_evidence, team_cost


def amount(value, label):
    if value is None:
        return None
    try:
        n = Decimal(str(value))
    except InvalidOperation:
        raise ValueError(label + "必须是有效数字") from None
    if not n.is_finite() or n < 0 or n > 10_000_000:
        raise ValueError(label + "超出范围")
    return n


def preview(payload, index=0):
    if not isinstance(payload, dict):
        raise ValueError("请选择一个商品 JSON 文件")
    product = payload.get("Product", payload.get("product"))
    if not isinstance(product, dict) or not isinstance(product.get("name"), str) or not product["name"].strip():
        raise ValueError("文件缺少 Product.name（商品名称）")
    fields = {k: product[k] for k in ("name", "style_code", "brand") if product.get(k)}
    rows = payload.get("CostRecord", payload.get("cost_records", []))
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError("CostRecord 必须是采购记录列表")
    if type(index) is not int or not 0 <= index < max(1, len(rows)):
        raise ValueError("请选择有效的采购记录")
    row = rows[index] if rows else {}
    product_id = product.get("product_id") or product.get("id")
    if product_id and row.get("product_id") and product_id != row["product_id"]:
        raise ValueError("采购记录和商品编号不一致")
    native = not rows and any(product.get(k) is not None for k in ("purchase_per_piece_yuan","stated_unit_variable_cost_yuan"))
    currency = row.get("currency", payload.get("currency", "CNY" if native else None))
    notes = []
    purchase_quantity = None
    if rows or native:
        if currency != "CNY":
            raise ValueError("金额需要标明 CNY，其他币种请先换算")
        cost = amount(product.get("purchase_per_piece_yuan") if native else row.get("unit_purchase_cost"), "单位进价")
        qty = amount(product.get("purchase_quantity") if native else row.get("quantity"), "采购数量")
        unit = row.get("quantity_unit", "件" if native else None)
        if qty is not None and unit == "件" and qty > 0 and qty == qty.to_integral_value():
            purchase_quantity = int(qty)
            notes.append(f"采购 {purchase_quantity} 件，用于分摊进货运费。当前库存需单独盘点。")
        elif qty is not None:
            notes.append("采购数量没有按正整数件导入，请核对单位。")
        if unit not in (None, "件"):
            raise ValueError("当前服装工作台按件计算，请先把套、箱等采购单位换算成件")
        if cost is not None:
            fields["unit_cost"] = cost
        fee = amount(product.get("fee_rate_pct") if native else row.get("fee_rate"), "渠道费率")
        if fee is not None:
            fields["fee_rate_pct"] = fee if native else fee * 100
        other = amount(product.get("other_variable_cost_per_piece_yuan") if native else row.get("other_variable_cost_per_unit"), "附加成本")
        if native and other is not None:
            fields["other_variable_cost"] = other
        elif rows:
            freight = amount(row.get("freight_total"), "总运费")
            packaging = amount(row.get("packaging_per_unit"), "每件包装")
            if None not in (freight, packaging, other) and (freight == 0 or purchase_quantity is not None):
                total = other + packaging + (freight / qty if freight else 0)
                fields["other_variable_cost"] = total.quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
            else:
                notes.append("每件附加成本保留未知；需补齐总运费、包装及其他费用，分摊运费还需件数。")
    stock=product.get("current_inventory",product.get("inventory_units"))
    if stock is not None:
        stock=field_evidence.number(stock,"盘点库存",integer=True)
        if stock:
            fields["quantity"]=stock
        else:
            notes.append("盘点库存为 0 件，暂时没有现货可售。")
    for name in ("ProductAttribute", "TrialPlan"):
        if payload.get(name):
            notes.append(name + " 未计入此次商品成本导入。")
    fields = {k:float(v) if isinstance(v, Decimal) else v for k,v in fields.items()}
    basis = team_cost.inspect(product.get("stated_unit_variable_cost_yuan"), fields) if native else None
    trial = (payload.get("TrialPlan") or {}).get("custom") if isinstance(payload.get("TrialPlan"),dict) else None
    if native and isinstance(trial,dict) and trial.get("price_yuan") is not None:
        fields["candidate_prices"] = [field_evidence.number(trial["price_yuan"], "试卖价",minimum=.01)]
    field_evidence.capture({}, {}, {"source":"manual","fields":fields})
    flags = [x.get("is_simulated", False) for x in (payload, product, row)]
    if any(type(x) is not bool for x in flags):
        raise ValueError("is_simulated 必须是 true 或 false")
    trace = {"product_id":product_id,"on_hand":stock,"purchase_quantity":purchase_quantity,"cost_record_id":row.get("cost_record_id"),
             "source_ref":row.get("source_ref"),"currency":currency,"quantity_unit":row.get("quantity_unit", "件" if native else None),
             "original_status":row.get("verification_status"),"original_date":row.get("purchase_date"),
             "is_simulated":any(flags) or product.get("data_source")=="simulated",
             "format":"李书赫服装导出" if native else "V0.3 商品契约"}
    retail = retail_evidence.import_records(payload, product_id, trace["is_simulated"])
    summary = retail_evidence.describe(retail_evidence.summarize({"imported_retail":retail}))
    if summary:
        notes.append(summary)
    return {"cost_basis":basis,"fields":fields,"records":len(rows),"trace":trace,"notes":notes,"retail":retail}


def migrate_purchase_quantity(state):
    evidence = state.get("field_evidence", {})
    trace = evidence.get("team_import", {})
    product = state.get("product", {})
    source = product.get("_sources", {}).get("quantity")
    if source == "confirmed_invoice":
        evidence["invoice_quantity"] = product.get("quantity")
    elif source == "confirmed_team" and "quantity" in trace.get("fields", []) and "purchase_quantity" not in trace:
        trace["purchase_quantity"] = product.get("quantity")
        trace["fields"].remove("quantity")
    else:
        return False
    dialogue_state.forget(product, "quantity")
    evidence.get("sources", {}).pop("quantity", None)
    dialogue_state.sync_facts(state["field_states"], product)
    return True


def confirm(product, evidence, extra):
    if extra.get("confirmed") is not True:
        raise ValueError("请先预览并确认商品字段")
    draft = preview(extra.get("payload"), extra.get("index", 0))
    previous = evidence.get("team_import", {})
    trace = draft["trace"]
    if previous and (previous["is_simulated"] != trace["is_simulated"] or
                     (previous.get("product_id") and trace["product_id"] and previous["product_id"] != trace["product_id"])):
        raise ValueError("请为另一商品或不同数据模式新建会话")
    basis = team_cost.choose(draft["cost_basis"],previous.get("cost_basis"),extra.get("cost_choice"))
    if basis:
        trace["cost_basis"] = basis
    for key in previous.get("fields", []):
        if key not in draft["fields"] and product.get("_sources", {}).get(key) == "confirmed_team":
            dialogue_state.forget(product, key)
            evidence.get("sources", {}).pop(key, None)
    field_evidence.capture(product, evidence, {"source":"manual","fields":draft["fields"]})
    trace["fields"] = list(draft["fields"])
    trace["confirmed_at"] = field_evidence.timestamp()
    evidence["team_import"] = trace
    evidence["imported_retail"] = draft["retail"]
    for key in draft["fields"]:
        product.setdefault("_sources", {})[key] = "confirmed_team"
        evidence["sources"][key]["source"] = trace["format"] + ("（模拟）" if trace["is_simulated"] else "（已核对）")
    return "已确认导入" + trace["format"] + ("（模拟数据）" if trace["is_simulated"] else "")
