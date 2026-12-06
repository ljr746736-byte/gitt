"""OpenAI Responses adapter for the pricing conversation."""
import json
import os
from pathlib import Path
import re
from backend import research_activity as activity
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.parse import urlsplit


class NoModelRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


urlopen = build_opener(NoModelRedirect()).open

FIELDS = {
    "name":"商品名", "unit_cost":"进货成本（元/件）", "other_variable_cost":"全部逐件附加费用（元/件）",
    "fee_rate_pct":"渠道费率，百分数；5表示5%", "min_unit_contribution":"目标最低单件贡献（元）",
    "fixed_cost_per_unit":"店主明确给出的每件固定开支分摊（元/件），与月租和逐件附加费分开",
    "quantity":"件数", "candidate_prices":"店主考虑的售价（元，多档用逗号分隔）",
    "goal":"orders（先试成交）或contribution（优先单件贡献）",
    "brand":"品牌", "style_code":"款号", "rent":"每月房租，以元计",
    "reference_price":"商品现有实际标价（人民币元）",
    "tryons":"本次观察中试穿的人数", "purchases":"同批观察中的成交人数，明确零成交可填0",
}
MODEL = "gpt-6.2-astra"
DEEPSEEK_MODEL = "deepseek-flash"
DEEPSEEK_ORIGIN = "https://api.deepseek.com"

def deepseek_key():
    directory = os.getenv("CREDENTIALS_DIRECTORY")
    if directory:
        path = Path(directory) / "DEEPSEEK_API_KEY"
        try:
            return path.read_text().strip()
        except FileNotFoundError:
            return ""
    return os.getenv("DEEPSEEK_API_KEY", "").strip()

def reasoning_options(model):
    if model == MODEL or model.startswith(MODEL + "-"):
        return {"reasoning": {"mode": "pro", "effort": "max"}}
    return {}

FOCUSES = ("price", "coupon", "rent", "adjust", "market", "method", "clarify", "brief", "explain", "experiment", "fee_limit")
TOOL = {"type":"function", "name":"evaluate_store_prices", "strict":True,
    "description":"提取本轮明确事实、识别店主需要的答案。金额由本机计算。",
    "parameters":{"type":"object","properties":{
        "changes":{"type":"array","items":{"type":"object","properties":{
            "field":{"type":"string","enum":list(FIELDS)}, "value":{"type":"string"},
            "quote":{"type":"string","description":"支持该字段的本轮原文"}},
            "required":["field","value","quote"],"additionalProperties":False}},
        "focus":{"type":"string","enum":list(FOCUSES)},
        "guidance":{"type":"string","description":"只在 method 或 clarify 时，针对当前问题给一条具体做法或追问。不要给金额、计算结果、降价或涨价结论。其余留空。"}},
        "required":["changes","focus","guidance"],"additionalProperties":False}}

RESEARCH_KINDS = ("product","deal","review","basic","web")
TOOL["parameters"]["properties"]["research"] = {
    "type":"object","additionalProperties":False,
    "properties":{"kinds":{"type":"array","items":{"type":"string","enum":list(RESEARCH_KINDS)}},
                  "subject":{"type":"string","description":"商品名、规格或款号，逐字取自本轮或商品档案；代词留空。"},
                  "topics":{"type":"array","items":{"type":"string"},"description":"本轮原文中需要查的公开属性或条件词，如掉色、退换货、会员券，每项不超过十八字。"},
                  "pricing_decision":{"type":"boolean"}},
    "required":["kinds","subject","topics","pricing_decision"]}
TOOL["parameters"]["required"].append("research")


class ProviderError(Exception):
    pass

def settings():
    return (os.getenv("OPENAI_API_KEY") or os.getenv("LLM_API_KEY") or "",
            os.getenv("OPENAI_MODEL") or os.getenv("LLM_MODEL") or MODEL,
            (os.getenv("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/"))

def request_tool(product, history, text, credentials=None, *, research_out=None):
    key, model, base = credentials or settings()
    from backend.shared_service import Service, Unavailable
    if isinstance(key, Service):
        safe_history = [{k: str(t[k])[:1200] for k in ("role","text","feedback") if k in t} for t in history[-8:]]
        try:
            result = key.call("dialogue", {"product": {k:v for k,v in product.items() if k in FIELDS},
                                          "history":safe_history,"message":text})
        except Unavailable as exc:
            raise ProviderError(str(exc)) from None
        if (not isinstance(result, dict) or not isinstance(result.get("changes"), list)
                or not all(isinstance(change, dict) for change in result["changes"])
                or not isinstance(result.get("research"), dict)
                or result.get("focus") not in (*FOCUSES, None)
                or not isinstance(result.get("guidance"), str) or not isinstance(result.get("model"), str)):
            raise ProviderError("联网模型返回的答复不完整。")
        if research_out is not None:
            research_out.update(result["research"])
        return result["changes"], result.get("focus"), result["guidance"], result["model"]
    managed = os.getenv("PRICEPILOT_MANAGED_PROVIDER") == "1" and base == "https://api.openai.com/v1"
    quick = managed and not re.search(r"(?:请|用|开启)?(?:GPT\s*)?深度(?:分析|思考|模式)", text, re.I)
    prefer_gpt = re.search(r"(?:请|用|让|切换到|只用)\s*(?:ChatGPT|GPT)", text, re.I)
    second_key = deepseek_key() if quick and not prefer_gpt else ""
    if second_key:
        try:
            return _provider_tool(product, history, text, (second_key, DEEPSEEK_MODEL, DEEPSEEK_ORIGIN), research_out, True)
        except ProviderError:
            activity.emit("DeepSeek 本次未完成，正在尝试 GPT")
    return _provider_tool(product, history, text, (key, model, base), research_out, quick)


def _provider_tool(product, history, text, credentials, research_out, quick):
    key, model, base = credentials
    instructions = ("你是零售小店的定价助手。优先识别店主最后一句究竟在问什么。"
        "price 是比较售价与贡献，coupon 是优惠券，rent 是固定开支和保本件数，adjust 是据实际成交调价，"
        "market 是同款报价，method 是询问具体经营方法，clarify 是意思不明确。"
        "brief 是用一句话给结论，explain 是解释当前建议，experiment 是店主想知道如何试价，fee_limit 是扣除未知费用前每件还能承担多少费用。只提取本轮明确的新事实和纠正，quote 必须逐字来自本轮。撤回填 unknown。"
        "你可以安排应用去什么值得买查资料。按店主本轮的真实意图选择 research.kinds，可多选。"
        "product 查相似款报价，deal 查优惠活动及券后条件，review 查评价和使用体验，basic 查商品型号、材质或规格，web 查站内其他公开资料，如售后、保修、具体活动规则。"
        "定价需要外部参考时，可同时选报价、评价；只算账、不要联网、补充数字或已有资料足够时选空数组。"
        "pricing_decision 表示本轮也在问自己的标价。subject 只给公开品名/款号，不包含经营数据。"
        "销量和报价不得猜测。渠道抽成为百分数。候选售价只填人民币，不要把券额、试穿数或销量当作价格。"
        "若店主明确反馈上一条没答到，以最新澄清为准。字段说明：" + json.dumps(FIELDS,ensure_ascii=False))
    messages = [{"role":"developer","content":instructions},{"role":"developer","content":
        "商品档案："+json.dumps({k:v for k,v in product.items() if k in FIELDS},ensure_ascii=False)}]
    for turn in history[-8:]:
        messages.append({"role":turn["role"],"content":turn["text"][:1200]})
        if turn.get("feedback") == "missed":
            messages.append({"role":"user","content":"上条回答没答到我的问题。以我的澄清为准。"})

    messages.append({"role":"user","content":text})
    body = {"model":model,"input":messages,"tools":[TOOL],"tool_choice":{"type":"function","name":TOOL["name"]},
            "parallel_tool_calls":False,"store":False}
    if base == DEEPSEEK_ORIGIN:
        body.pop("store")
        body.pop("parallel_tool_calls")
        body["reasoning"] = {"effort":"none"}
        body["max_output_tokens"] = 1100
        data = _post(body, credentials, 8)
    elif quick:
        if reasoning_options(model):
            body["reasoning"] = {"effort":"low"}
        body["max_output_tokens"] = 2048
        data = _post(body, credentials, 24)
    else:
        body.update(reasoning_options(model))
        data = submit(body,credentials,timeout=240 if "reasoning" in body else 32)
    try:
        if data.get("status") != "completed" or not isinstance(data.get("model"),str) or not data["model"]:
            raise ValueError()
        calls = [item for item in data["output"] if item["type"] == "function_call"]
        if len(calls) != 1 or calls[0]["name"] != TOOL["name"]:
            raise ValueError()
        result = json.loads(calls[0]["arguments"])
        changes = result["changes"]
        if (not isinstance(changes,list) or len(changes)>20 or not all(isinstance(c,dict) for c in changes)
                or result["focus"] not in FOCUSES or not isinstance(result["guidance"],str)):
            raise ValueError()
        plan=result.get("research")
        if research_out is not None and isinstance(plan,dict):
            kinds=plan.get("kinds")
            if (isinstance(kinds,list) and len(kinds)<=len(RESEARCH_KINDS) and all(k in RESEARCH_KINDS for k in kinds)
                    and isinstance(plan.get("subject"),str) and type(plan.get("pricing_decision")) is bool):
                research_out.update(kinds=list(dict.fromkeys(kinds)),subject=plan["subject"].strip()[:100],
                                    deciding=plan["pricing_decision"],topics=plan.get("topics",[]) if isinstance(plan.get("topics"),list) else [])
        return changes, result["focus"], result["guidance"][:350], data["model"]
    except (AttributeError,KeyError,IndexError,TypeError,ValueError):
        raise ProviderError("模型未按约定返回定价工具结果。") from None


def read_stream(response):
    data_lines=[]
    for raw in response:
        line=raw.decode("utf-8").rstrip("\r\n")
        if line.startswith("data:"):
            data_lines.append(line[5:].lstrip())
        elif not line and data_lines:
            payload="\n".join(data_lines);data_lines=[]
            if payload=="[DONE]": break
            event=json.loads(payload)
            kind=event.get("type")
            if kind=="response.completed" and isinstance(event.get("response"),dict):
                return event["response"]
            if kind in ("response.failed","response.incomplete","error"):
                raise ProviderError("模型本次未完成响应。")
            if kind=="response.reasoning_summary_text.delta" and isinstance(event.get("delta"),str):
                section=f"summary-{event.get('item_id','')}-{event.get('summary_index',0)}"
                activity.emit("模型公开摘要",event["delta"],section=section)
            if kind=="response.web_search_call.searching":
                activity.emit("网页搜索工具已开始检索")
    raise ProviderError("模型数据流提前结束。")

def submit(body, credentials, *, timeout):
    if os.getenv("PRICEPILOT_MANAGED_PROVIDER") == "1":
        body = {**body, "max_output_tokens":4096}
    if activity.current():
        body={**body,"stream":True}
        if credentials[1].startswith(("gpt-6","gpt-5","o3","o4")):
            body["reasoning"]={**body.get("reasoning",{}),"summary":"auto"}
    return _post(body,credentials,timeout)

def _post(body, credentials, timeout):
    key, _, base = credentials
    parts = urlsplit(base)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
        raise ProviderError("请核对服务端 HTTPS API 地址。")
    request = Request(base + "/responses", data=json.dumps(body).encode(),
                      headers={"Authorization":"Bearer "+key,"Content-Type":"application/json"})
    try:
        with urlopen(request,timeout=timeout) as response:
            content_type=response.headers.get("Content-Type","") if getattr(response,"headers",None) else ""
            if "text/event-stream" in content_type:
                return read_stream(response)
            data = json.load(response)
            if not isinstance(data,dict):
                raise ValueError
            return data
    except HTTPError as exc:
        summary_unavailable=False
        if exc.code in (400,403) and "summary" in body.get("reasoning",{}):
            error_detail=exc.read(8192).lower()
            summary_unavailable=b"summary" in error_detail or b"summaries" in error_detail
        if summary_unavailable:
            updated={**body,"reasoning":dict(body["reasoning"])}
            updated["reasoning"].pop("summary")
            if not updated["reasoning"]: updated.pop("reasoning")
            return _post(updated,credentials,timeout)
        reason = {400:"请核对模型是否支持 Responses 和函数调用",401:"Key 无效",403:"账号没有访问权限",
                  404:"请检查模型名与项目权限",429:"额度或调用频率受限"}.get(exc.code,"服务未完成请求")
        raise ProviderError(f"模型接口 HTTP {exc.code}，{reason}。") from None
    except (OSError,URLError,ValueError):
        raise ProviderError("模型连接超时、网络不可用或响应格式异常。") from None
