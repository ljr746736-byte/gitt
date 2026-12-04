"""可选模型适配器。所有价格和可选择的解释都来自已经计算的建议。"""
import json
import os

import httpx
from openai import OpenAI, APIError

BASIS = {
    "blocked": "库存或成本护栏阻止本次定价。",
    "no_history": "暂无可比试销记录。竞品挂牌价只用于描述市场。",
    "hold": "当前数据或调价间隔不足以支持新一轮试调。",
    "trial_signal": "模拟的等量曝光下，较高价格组的贡献更高，值得小步复测。",
}
NEXT = {
    "check_constraints": "补充库存或核对变动成本，再提交试销方案。",
    "trial": "先取得经营者同意，再在可比时段分配相近曝光；记录访客、成交、退款及缺货。",
    "observe": "维持当前售价，记录曝光、订单和库存后再复盘。",
    "small_step": "送审一个小步试价，到下一轮用相同口径复盘。",
}
TOOL = {"type": "function", "function": {"name": "read_pricing_basis", "strict": True,
        "description": "读取本次已经核算的指标和允许的解释标识。",
        "parameters": {"type": "object", "properties": {}, "required": [],
                       "additionalProperties": False}}}


def simulated_transport(mode, plan):
    def serve(request):
        body = json.loads(request.content)
        if mode == "model429":
            return httpx.Response(429, json={"error": {"message": "fixture quota"}})
        message = {"role": "assistant", "content": None}
        finish = "stop"
        if "tools" in body:
            name = "change_price" if mode == "badtool" else "read_pricing_basis"
            message["tool_calls"] = [{"id": "sim1", "type": "function",
                                     "function": {"name": name, "arguments": "{}"}}]
            finish = "tool_calls"
        else:
            content = {"basis": plan["basis"], "next": plan["next"]}
            if mode == "badjson":
                content["proposed_cents"] = 1
            message["content"] = json.dumps(content)
        return httpx.Response(200, json={"id": "sim", "created": 1, "model": "fixture",
               "object": "chat.completion", "choices": [{"index": 0, "message": message,
               "finish_reason": finish}]})
    return httpx.MockTransport(serve)


def explain(plan, mode):
    expected = {"basis": plan["basis"], "next": plan["next"]}
    result = {"basis_text": BASIS[plan["basis"]], "next_text": NEXT[plan["next"]],
              "mode": mode, "tool_reads": 0, "status": "template"}
    if plan["source_status"] != "fixture":
        result["basis_text"] += " 本次竞品来源不可用，未引用市场价格。"
    if mode == "offline":
        return result
    live = mode == "live"
    key = os.environ.get("OPENAI_API_KEY") if live else "local-fixture"
    model = os.environ.get("OPENAI_MODEL") if live else "fixture"
    if not (model and key):
        return {**result, "status": "fallback_missing_config"}
    transport = None if live else simulated_transport(mode, plan)
    messages = [{"role": "user", "content": "请调用只读工具，依据其结果选取对应的依据和行动标识。"}]
    schema = {"type": "object", "properties": {k: {"type": "string", "enum": [v]}
              for k, v in expected.items()}, "required": list(expected), "additionalProperties": False}
    try:
        with httpx.Client(transport=transport, timeout=8) as http, OpenAI(
                api_key=key, base_url="https://api.openai.com/v1", max_retries=0,
                timeout=8, http_client=http) as client:
            first = client.chat.completions.create(model=model, messages=messages, tools=[TOOL],
                        tool_choice={"type": "function", "function": {"name": "read_pricing_basis"}})
            msg = first.choices[0].message
            calls = msg.tool_calls or []
            if len(calls) != 1 or calls[0].function.name != "read_pricing_basis":
                raise ValueError("unexpected tool")
            call = calls[0]
            if json.loads(call.function.arguments) != {}:
                raise ValueError("unexpected arguments")
            result["tool_reads"] = 1
            messages += [{"role": "assistant", "tool_calls": [
                {"id": call.id, "type": "function", "function": {"name": call.function.name,
                 "arguments": call.function.arguments}}]},
                {"role": "tool", "tool_call_id": call.id, "content": json.dumps(plan)}]
            second = client.chat.completions.create(model=model, messages=messages,
                        response_format={"type": "json_schema", "json_schema": {
                            "name": "pricing_basis", "strict": True, "schema": schema}})
            if json.loads(second.choices[0].message.content or "null") != expected:
                raise ValueError("invalid output")
            result["status"] = "live_validated" if live else "mock_validated"
    except (APIError, ValueError, IndexError, AttributeError, TypeError) as error:
        result["status"] = "fallback_" + type(error).__name__
    return result
