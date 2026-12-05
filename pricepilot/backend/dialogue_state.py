"""Persist the disposition of a field separately from its arithmetic value."""
import re

from backend import gpt_dialogue as gpt

LABELS = {**gpt.FIELDS, "name":"商品名称", "unit_cost":"进货成本", "other_variable_cost":"逐件附加费用",
          "fee_rate_pct":"渠道抽成", "min_unit_contribution":"最低单件贡献", "fixed_cost_per_unit":"每件固定成本分摊",
          "candidate_prices":"候选售价", "usd_rate":"美元结算汇率", "batch_yield":"报损分摊",
          "coupon.amount":"券额", "coupon.payer":"券的承担方", "coupon.basis":"券的计费基准",
          "coupon.share":"商家分摊券额", "coupon.eligibility":"用券门槛", "rent":"月租金"}
CORE = ("unit_cost","other_variable_cost","fee_rate_pct","min_unit_contribution","fixed_cost_per_unit")
# These are demo assumptions, never inferred from the product category.
DEFAULTS = {"other_variable_cost":(0,"0 元/件"),"fee_rate_pct":(5,"5%"),
            "min_unit_contribution":(0,"0 元/件（只看保本）"),"fixed_cost_per_unit":(0,"0 元/件")}
QUESTIONS = {"name":"你给哪件商品定价？","unit_cost":"这件商品的进货成本是多少元？",
    "candidate_prices":"你想比较哪些售价？","other_variable_cost":"每件包装、运费等附加费用合计多少元？",
    "fee_rate_pct":"渠道按售价抽成多少？","min_unit_contribution":"每卖一件，你希望至少留下多少元？",
    "fixed_cost_per_unit":"每件商品要分摊多少元的固定开支？","rent":"每月房租是多少元？",
    "reference_price":"现在实际卖多少元？","tryons":"同一时段有多少人试穿？","purchases":"其中有多少人成交？"}
ALIASES = {
    "fixed_cost_per_unit":r"固定(?:开支|费用|成本)(?:分摊)?|固定分摊",
    "other_variable_cost":r"包装|运费|物流费|逐件附加|附加费用|其他(?:费用|成本)",
    "unit_cost":r"进价|进货(?:成本|价)?|拿货(?:价)?|采购成本",
    "fee_rate_pct":r"抽成|佣金|费率|渠道费|平台费|手续费|(?:渠道|平台)按售价抽",
    "min_unit_contribution":r"最低(?:贡献|利润)|目标(?:贡献|利润)|利润目标|至少(?:要)?留|留出|想留|只留|贡献目标",
    "candidate_prices":r"候选价|候选售价","quantity":r"库存|数量","name":r"商品名|品类",
    "brand":r"品牌","style_code":r"款号|货号|SKU","rent":r"房租|租金","usd_rate":r"汇率",
    "reference_price":r"现价|现在售价","tryons":r"试穿人数","purchases":r"成交人数",
    "coupon.payer":r"券的承担方|谁承担券","coupon.amount":r"券额|优惠券金额",
    "coupon.basis":r"券的计费基准","goal":r"试卖目标"
}
ANALYZE = re.compile(r"(?:先|直接|立即|现在)(?:给我|帮我|做个|做|出|开始|进行)?(?:基础)?(?:分析|测算|试算|估算|算算|算一下|算|出报告)|缺失(?:的)?数据以后再补|以后再补(?:数据|资料)|别再问|不要再问")
UNKNOWN = re.compile(r"不知道|没有概念|没[啥有]?概念|没把握|没想好|不太?清楚|不确定|暂时?未知|未知|不了解|说不准|记不清|还没拿到|没拿到|还没确定")
SKIP = re.compile(r"跳过|不重要|不想(?:自己)?决定|不是我(?:想|希望)决定的|不打算决定|以后再补|稍后再补|先不(?:填|说|管|决定)|暂不(?:填|决定)|不希望决定")
DEFAULT = re.compile(r"(?:按|用|采用|使用|选|同意|设为|取|接受|走)(?:你(?:给)?的|系统的?)?(?:默认|缺省)(?:值)?|^(?:就)?(?:默认|缺省)(?:值)?$")
NA = re.compile(r"不适用|不涉及|用不着|不需要(?:分摊|抽成|计入)")
NEG_DEFAULT = re.compile(r"(?:不要|不同意|不想|别|不用|不按).{0,5}(?:默认|缺省)")
STATUS_NAMES = {"known":"已提供","unknown":"未知","defaulted":"采用默认值","not_applicable":"不适用","pending":"待确认"}

def disposition(clause):
    if NEG_DEFAULT.search(clause): return "unknown","declined_default"
    if NA.search(clause): return "not_applicable","not_applicable"
    if DEFAULT.search(clause) and not re.search(r"吗|是否|能不能",clause) and not re.search(r"默认.{0,3}(?:是多少|多少|是什么|什么意思)|默认.{0,2}[?？]",clause):
        return "defaulted","consent"
    if SKIP.search(clause): return "unknown","skipped"
    if UNKNOWN.search(clause): return "unknown","unknown"
    return None

def fresh():
    return {"status":"pending","value":None,"asked_turn":None}

def read_value(product, field):
    if field.startswith("coupon."):
        return product.get("coupon",{}).get(field.split(".")[1])
    return product.get(field)

def forget(product, field):
    if field.startswith("coupon."):
        product.get("coupon",{}).pop(field.split(".")[1],None)
    else:
        product.pop(field,None)
    product.get("_sources",{}).pop(field,None)
    product.get("_quotes",{}).pop(field,None)

def sync_facts(ledger, product):
    for k,slot in ledger.items():
        val=read_value(product,k)
        if val is not None:
            slot.update(status="known",value=val,reason="provided")
            slot.pop("answer",None)
            if k in product.get("unknown_fields",[]):
                product["unknown_fields"].remove(k)
        elif slot["status"]=="known" or k in product.get("unknown_fields",[]) and slot["status"]=="pending":
            slot.update(status="unknown",value=None,reason="unknown")

def initialize(state):
    product=state.setdefault("product",{})
    if "field_states" in state:
        return state["field_states"]
    ledger=state["field_states"]={k:fresh() for k in LABELS}
    # Old versions could record an unlabelled reply such as “我不知道” as the product name.
    if isinstance(product.get("name"),str) and disposition(product["name"]):
        forget(product,"name")
        ledger["name"].update(status="unknown",reason="legacy_answer")
    sync_facts(ledger,product)
    from backend.store_dialogue import QUESTIONS as old_questions
    history=state.get("history",[])
    last=[]
    for i,turn in enumerate(history):
        if turn.get("role")=="assistant":
            last=[k for k,q in old_questions.items() if q in turn["text"]]
            for k in last:
                if ledger[k]["asked_turn"] is None: ledger[k]["asked_turn"]=i
    state["active_field"]=next((k for k in last if ledger[k]["status"]=="pending"),None)
    return ledger

def parse(text, active):
    """Unlabelled answers address only the last emitted question. Scoped clauses may override other fields."""
    choices={}
    contextual=[active] if active else []
    facts=[]
    analyze=bool(ANALYZE.search(text))
    for part in re.split(r"[，,。；;！!\n]|(?:但是|不过|然后|但(?=.{1,12}(?:元|%|默认)))",text):
        part=part.strip()
        if not part: continue
        intent=disposition(part)
        keys=[k for k,pattern in ALIASES.items() if re.search(pattern,part,re.I)]
        if intent:
            if intent[0]=="defaulted" and re.search(r"(?:全部|都|剩下|其余|所有)",part) and not keys:
                keys=list(DEFAULTS)
            elif not keys:
                keys=contextual
            for k in keys: choices[k]=(*intent,part)
            if keys: contextual=keys
            # Keep explicit facts preceding a named disposition even without a comma.
            if re.search(r"\d",part):
                facts.append(part)
        elif not ANALYZE.fullmatch(part):
            facts.append(part)
            if keys:
                contextual=keys
                if re.search(r"\d",part):
                    for k in keys: choices.pop(k,None)
    return choices,analyze,"，".join(facts)

def apply(ledger, product, choices):
    notices=[]
    for k,(status,reason,words) in choices.items():
        if reason=="consent" and ledger[k]["status"]!="pending" and re.search(r"其余|剩下",words):
            continue
        if reason=="consent" and ledger[k]["status"]=="known" and re.search(r"所有|全部|都",words):
            continue
        forget(product,k)
        value=None
        if status=="defaulted":
            if k in DEFAULTS:
                value,display=DEFAULTS[k]
                notices.append(f"{LABELS[k]}按你同意的默认值 {display} 试算。")
            else:
                status,reason="unknown","no_default"
                notices.append(f"{LABELS[k]}没有预设值，已保留未知。")
        elif status=="not_applicable":
            notices.append(f"{LABELS[k]}已记为不适用。")
        else:
            notices.append(f"{LABELS[k]}已{'跳过' if reason=='skipped' else '记为未知'}。")
        ledger[k].update(status=status,value=value,reason=reason,answer=words)
        unknown=product.setdefault("unknown_fields",[])
        if status=="unknown" and k not in unknown: unknown.append(k)
        elif status!="unknown" and k in unknown: unknown.remove(k)
    return notices

def effective(product,ledger):
    inputs=dict(product)
    for k,slot in ledger.items():
        if slot["status"]=="defaulted":
            inputs[k]=slot["value"]
        elif slot["status"]=="not_applicable" and k in ("fixed_cost_per_unit","fee_rate_pct","other_variable_cost"):
            inputs[k]=0
    return inputs

def ask(state, candidates, turn):
    ledger=state["field_states"]
    for k,question in candidates:
        slot=ledger[k]
        if slot["status"]=="pending" and slot["asked_turn"] is None:
            slot["asked_turn"]=turn
            state["active_field"]=k
            if k in DEFAULTS:
                question+=f" 可回复“按默认值”（{DEFAULTS[k][1]}）或“跳过”。"
            return question
    state["active_field"]=None
    return ""

def reply_to_special(product,field,answer):
    # Follow-up controls may accept a short, unlabelled answer to the one visible question.
    amount=re.fullmatch(r"(\d+(?:\.\d{1,2})?)\s*(?:元|块)?[。]?",answer)
    if field in ("coupon.amount","coupon.share") and amount:
        product.setdefault("coupon",{})[field.split(".")[1]]=float(amount[1])
    elif field=="coupon.payer":
        payer={"商家":"store","我们":"store","店铺":"store","平台":"platform"}.get(answer)
        if payer: product.setdefault("coupon",{})["payer"]=payer
