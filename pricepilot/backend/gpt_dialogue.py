"""OpenAI-compatible chat completion with one pricing tool; credentials stay on the server."""
import json
import os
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
    "quantity":"件数", "candidate_prices":"店主考虑的售价（元，多档用逗号分隔）",
    "goal":"orders（先试成交）或contribution（优先单件贡献）",
    "brand":"品牌", "style_code":"款号",
}
TOOL = {"type":"function","function":{"name":"evaluate_store_prices",
    "description":"将本轮店主明确说出或纠正的字段交给定价程序。仅追问时提供空变更。",
    "parameters":{"type":"object","properties":{"changes":{"type":"array","items":{"type":"object",
        "properties":{"field":{"type":"string","enum":list(FIELDS)},"value":{"type":"string"},
                      "quote":{"type":"string","description":"本轮店主原话中支持变更的原文片段"}},
        "required":["field","value","quote"],"additionalProperties":False}}},"required":["changes"],"additionalProperties":False}}}

class ProviderError(Exception):
    pass

def settings():
    return (os.getenv("OPENAI_API_KEY") or os.getenv("LLM_API_KEY") or "",
            os.getenv("OPENAI_MODEL") or os.getenv("LLM_MODEL") or "gpt-4o-mini",
            (os.getenv("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/"))

def complete(messages, **options):
    key,model,base=settings()
    parts=urlsplit(base)
    if parts.scheme!="https" or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
        raise ProviderError("请核对服务端 HTTPS API 地址。")
    req=Request(base+"/chat/completions",data=json.dumps({"model":model,"messages":messages,**options}).encode(),
                headers={"Authorization":"Bearer "+key,"Content-Type":"application/json"})
    try:
        with urlopen(req,timeout=22) as response:
            body=json.load(response)
        message=body["choices"][0]["message"]
        if not isinstance(message,dict):
            raise ValueError()
        return message
    except HTTPError as exc:
        reason={401:"Key 无效",403:"账号没有访问权限",404:"请检查服务地址或模型名",429:"额度或调用频率受限"}.get(exc.code,"服务未完成请求")
        raise ProviderError(f"模型接口 HTTP {exc.code}，{reason}。") from None
    except (OSError,URLError,ValueError,TypeError,IndexError,KeyError):
        raise ProviderError("模型连接超时、网络不可用或响应格式异常。") from None

def request_tool(product,history,text):
    prompt=("你是「定价AI」，帮助服装店主给新品定价。本轮先调用工具，报价和利润交给程序计算。字段为 "+json.dumps(FIELDS,ensure_ascii=False)+
        "。仅从当前店主原话提取明确的新事实或纠正，参考已有会话消解指代；不要重复旧值，不编造缺失数字。"
        "不知道或撤回某字段可传 value=unknown；查询为何这样定价时传空数组。quote 必须逐字来自本轮。金额、数量用阿拉伯数字。")
    messages=[{"role":"system","content":prompt},{"role":"system","content":"上次已知商品资料："+json.dumps({k:v for k,v in product.items() if k in FIELDS},ensure_ascii=False)}]
    messages.extend({"role":v["role"],"content":v["text"][:1000]} for v in history[-8:])
    messages.append({"role":"user","content":text})
    assistant=complete(messages,tools=[TOOL],tool_choice={"type":"function","function":{"name":"evaluate_store_prices"}})
    try:
        calls=assistant["tool_calls"]
        if len(calls)!=1 or calls[0]["function"]["name"]!="evaluate_store_prices" or not calls[0]["id"]:
            raise ValueError()
        changes=json.loads(calls[0]["function"]["arguments"])["changes"]
        if not isinstance(changes,list) or len(changes)>20 or not all(isinstance(c,dict) for c in changes):
            raise ValueError()
    except (TypeError,ValueError,IndexError,KeyError):
        raise ProviderError("模型未按约定调用定价工具。") from None
    messages.append({"role":"assistant","content":assistant.get("content"),"tool_calls":calls})
    return changes,messages,calls[0]["id"]

def explain(messages,call_id,result):
    messages=[*messages,{"role":"tool","tool_call_id":call_id,"content":json.dumps(result,ensure_ascii=False)},
              {"role":"system","content":"用两三句自然中文直接回答店主最新问题，若缺信息就追问工具列出的关键字段。涉及金额和选择只引用本轮工具结果，情景是假设。不要替商家确认改价。"}]
    message=complete(messages,tools=[TOOL],tool_choice="none")
    content=message.get("content")
    if not isinstance(content,str) or not content.strip():
        raise ProviderError("模型没有返回解读正文。")
    return content.strip()
