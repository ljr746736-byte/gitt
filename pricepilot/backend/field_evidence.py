"""Confirmed retail inputs and price evidence for one product session."""
import math
import re
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from backend import store_dialogue as store

SOURCES = {"tag":"吊牌", "invoice":"进货单", "voice":"口述", "manual":"手工录入"}
TEXT = {"name":"品名", "style_code":"型号 / 货号", "barcode":"商品条码", "brand":"品牌", "spec":"面料 / 规格"}
NUMBERS = {"unit_cost":"进货单价", "tag_price":"吊牌价", "quantity":"数量",
           "other_variable_cost":"每件附加费用", "fee_rate_pct":"渠道费率",
           "min_unit_contribution":"最低单件贡献"}
METHODS = {"survey":"匿名询价", "reservation":"预约意愿", "trial":"实际试卖"}

def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def valid_gtin(value):
    if not isinstance(value,str):
        return None
    code=re.sub(r"[\s-]", "", value)
    if not re.fullmatch(r"[0-9]+",code) or len(code) not in (8,12,13,14) or len(set(code))==1:
        return None
    total=sum(int(digit)*(3 if i%2 else 1) for i,digit in enumerate(reversed(code)))
    return code if total%10==0 else None


def number(value, title, integer=False, minimum=0):
    try:
        n = Decimal(str(value))
    except InvalidOperation:
        raise ValueError(title+"需要填写数字") from None
    if not n.is_finite() or not minimum <= n <= 10000000 or n != n.quantize(Decimal("0.01")):
        raise ValueError(title+"超出范围或小数超过两位")
    if integer and n != int(n):
        raise ValueError(title+"需要填写整数")
    return int(n) if integer else float(n)

def capture(product, evidence, body):
    source = body.get("source")
    fields = body.get("fields")
    if source not in SOURCES:
        raise ValueError("请选择资料来源")
    if not isinstance(fields,dict) or not fields:
        raise ValueError("没有可保存的商品资料。请先识别照片，或在手工录入中填写商品名。")
    confirmed = {}
    for k,v in fields.items():
        if k=="barcode":
            code=valid_gtin(v)
            if not code: raise ValueError("请核对商品条码的位数和数字")
            confirmed[k]=code
        elif k in TEXT and isinstance(v,str) and 0 < len(v.strip()) <= 80:
            confirmed[k] = v.strip()
        elif k in NUMBERS:
            confirmed[k] = number(v,NUMBERS[k],k=="quantity",1 if k=="quantity" and source=="invoice" else 0)
            if k=="fee_rate_pct" and confirmed[k]>=100:
                raise ValueError("渠道费率必须小于 100%")
        elif k=="candidate_prices" and isinstance(v,list) and 1<=len(v)<=12:
            confirmed[k] = sorted({number(p,"试卖价",minimum=0.01) for p in v})
        elif k=="goal" and v in ("orders","contribution"):
            confirmed[k]=v
        else:
            raise ValueError("请检查商品字段和内容长度")
    for key in ("name","style_code","brand","barcode"):
        if product.get(key) and key in confirmed and product[key]!=confirmed[key]:
            raise ValueError("该字段与当前商品档案不同。另一款商品请先开启新会话。")
    catalog = body.get("catalog_fields")
    for k,v in confirmed.items():
        if source=="invoice" and k=="quantity":
            evidence["invoice_quantity"]=v
            continue
        if k in ("tag_price","spec","barcode"):
            product[k]=v
        else:
            value = ",".join(map(str,v)) if k=="candidate_prices" else v
            store.assign(product,k,value,"confirmed_"+source,str(v))
        evidence.setdefault("sources",{})[k]={"source":(SOURCES[source] if (source in ("voice","manual") or k in TEXT or (source=="tag" and k=="tag_price") or (source=="invoice" and k in ("quantity","unit_cost"))) else "手工录入"),"at":timestamp(),"value":v}
        if (source=="tag" and isinstance(catalog,dict) and confirmed.get("barcode") and catalog.get("barcode")==confirmed["barcode"]
                and k in ("brand","spec","name") and catalog.get(k)==v):
            code=confirmed["barcode"]
            if len(code)==13 and code.startswith(("978","979")):
                evidence["sources"][k].update(source="店主核对的 Open Library 图书目录", url="https://openlibrary.org/isbn/"+code)
            else:
                evidence["sources"][k].update(source="店主核对的 Open Food Facts 条码目录", url="https://world.openfoodfacts.org/product/"+code)
    return SOURCES[source]+"已核对"

def observation(evidence, body):
    method=body.get("method")
    if method not in METHODS:
        raise ValueError("请选择询价、预约或实际试卖")
    price=number(body.get("price"),"测试售价",minimum=0.01)
    n=number(body.get("n"),"接触人数",True,1)
    yes=number(body.get("yes"),"愿买或成交人数",True)
    if yes>n:
        raise ValueError("愿买或成交人数不能超过接触人数")
    note=body.get("note","")
    if not isinstance(note,str) or len(note)>160:
        raise ValueError("实验条件限 160 字")
    rows=evidence.setdefault("observations",[])
    if len(rows)>=120: raise ValueError("本商品最多保留120组记录")
    record=dict(method=method,price=price,n=n,yes=yes,note=note,comparable=body.get("comparable") is True,at=timestamp())
    for flag in ("stockout", "is_simulated"):
        if flag in body:
            if type(body[flag]) is not bool:
                raise ValueError("缺货和模拟标记须为 true 或 false")
            record[flag] = body[flag]
    if method=="reservation" and body.get("booked") not in (None,""):
        booked=number(body["booked"],"已登记人数",True)
        if booked>yes:
            raise ValueError("已登记人数不能超过这组愿意预约的人数")
        record["booked"]=booked
    rows.append(record)
    return METHODS[method]+"已记录"

def add_quote(evidence,ref,match):
    if match not in ("exact","similar"): raise ValueError("请选择同款或相似款")
    rows=evidence.setdefault("quotes",[])
    identity=lambda q:(q["source"],q.get("url") or q["title"],q["price_type"])
    rows[:]=[q for q in rows if identity(q)!=identity(ref)]
    if len(rows)>=20: raise ValueError("每款最多选用20条报价")
    rows.append({**ref,"match":match})

def candidates(inputs,evidence):
    if inputs.get("candidate_prices"): return inputs
    measured={s["price"] for s in evidence.get("observations",[]) if s["method"]!="reservation"}
    # When no owner-specified or tested prices exist, try the median of each comparable group.
    if not measured:
        from backend.retail_evidence import summarize
        market = summarize(evidence)["reference"]
        if market is not None:
            measured.add(market)
    if not measured:
        from statistics import median
        for match,kind in {(q["match"],q["price_type"]) for q in evidence.get("quotes",[])}:
            prices=[q["price"] for q in evidence["quotes"] if q["match"]==match and q["price_type"]==kind]
            if prices: measured.add(round(median(prices),2))
    if measured: return {**inputs,"candidate_prices":sorted(measured)}
    return inputs

def apply(report, evidence, inputs):
    """Cost constraints first. Compare like evidence at the actual candidate prices."""
    if not evidence or not any(evidence.values()): return
    from statistics import median
    groups={}
    for q in evidence.get("quotes",[]):
        groups.setdefault((q["match"],q["price_type"]),[]).append(q["price"])
    benchmarks=[dict(match=m,kind=k,n=len(v),low=min(v),high=max(v),median=round(median(v),2))
                for (m,k),v in groups.items()]
    samples=defaultdict(lambda:[0,0])
    comparable={}
    reservation_followup=defaultdict(lambda: [0,0])
    for s in evidence.get("observations",[]):
        if s["method"]=="reservation" and s.get("booked") is not None:
            followup=reservation_followup[s["price"]]
            followup[0]+=s["booked"]
            followup[1]+=s["n"]
        key=(s["price"],s["method"])
        v=samples[key]
        v[0]+=s["yes"]
        v[1]+=s["n"]
        comparable[key]=comparable.get(key,True) and s.get("comparable") is True
    rows=[]
    units={r["price"]:r for r in report["simulation"]["candidate_results"]}
    sensitivities={r["price"]:r for r in report.get("sensitivity",[]) if not r["illustrative"]}
    for price in sorted(set(inputs.get("candidate_prices",[]))|set(units)|{p for p,_ in samples}):
        unit=units.get(price)
        contribution=(unit or sensitivities.get(price,{})).get("unit_contribution")
        row=dict(price=price,contribution=contribution,eligible=unit["feasible"] if unit else (contribution>0 if contribution is not None and inputs.get("min_unit_contribution") is None else None),
                 candidate=(price in units or price in inputs.get("candidate_prices",[])))
        for method in METHODS:
            if (price,method) in samples:
                yes,n=samples[price,method]
                row[method]=dict(n=n,yes=yes,rate=yes/n,per_visitor=round(contribution*yes/n,4) if method=="trial" and contribution is not None else None)
        if "reservation" in row:
            booked, tracked=reservation_followup[price]
            row["reservation"].update(booked=booked if tracked else None, tracked=tracked)
        rows.append(row)
    notes=[]
    if benchmarks: notes.append("同款与相似款、普通标价与优惠价分别统计。所选报价只代表这些商品。")
    if any("survey" in r for r in rows): notes.append("问卷反映受访者口头意愿；可用来选试卖档，销量仍需试卖核对。")
    if any("reservation" in r for r in rows): notes.append("愿预约与已登记分别计数。收入和每位访客贡献只按实际付款记录测算。")
    if any("trial" in r for r in rows): notes.append("每位访客贡献 = 单件贡献 × 付款人数 ÷ 接触人数。仅适用于每人购买一件、渠道和促销条件可比的记录。")
    goal=inputs.get("goal")
    eligible=[r for r in rows if r["eligible"] is True and r["candidate"]]
    if len(eligible)>=2:
        method=next((m for m in ("trial","survey") if all(m in r and comparable.get((r["price"],m)) for r in eligible)),None)
        metric="rate" if goal=="orders" else "per_visitor"
        if method and goal and (method=="trial" or goal=="orders"):
            best=max(r[method][metric] for r in eligible)
            top=[r for r in eligible if math.isclose(r[method][metric],best)]
            label="实际付款比例" if method=="trial" and goal=="orders" else "每位访客贡献" if method=="trial" else "口头愿买比例"
            tie=len(top)>1
            chosen=None if tie else top[0]["price"]
            constraint="已覆盖已知变动成本，最低单件贡献目标仍待确认。" if report.get("kind")=="conditional" else "先筛除未达到贡献底线的价格。"
            report["recommendation"]={"price":chosen,"basis":constraint+f"按本次{METHODS[method]}的{label}比较。"+("多档并列，可继续试卖。" if tie else f"{chosen:g} 元这一档较高，建议小批复测。")}
        elif samples: notes.append("各档数据或可比条件未确认，或尚未选经营目标；保留成本模型的条件判断。")
    sources={k:v for k,v in evidence.get("sources",{}).items() if inputs.get(k)==v["value"]}
    report["field_evidence"]=dict(rows=rows,benchmarks=benchmarks,notes=notes,sources=sources)
