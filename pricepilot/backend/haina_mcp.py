"""Read the permitted product-comment tool from Haina's Streamable HTTP server."""
import json
import time
from urllib.request import Request

LIMIT = 4 * 1024 * 1024
PROTOCOL = "2025-06-18"

def read_message(response, call_id):
    if response.headers.get_content_type() != "text/event-stream":
        raw = response.read(LIMIT+1)
        if len(raw)>LIMIT:
            raise ValueError("评价响应过大")
        return json.loads(raw)
    used = 0
    parts = []
    while used <= LIMIT:
        line = response.readline(LIMIT-used+1)
        if not line:
            break
        used += len(line)
        if used > LIMIT:
            break
        if not line.strip() and parts:
            event = json.loads(b"\n".join(parts))
            if isinstance(event,dict) and event.get("id")==call_id:
                return event
            parts=[]
        elif line.startswith(b"data:"):
            parts.append(line[5:].strip())
    raise ValueError("未收到完整的评价结果")

def reviews(key, query, opener, gateway, parse, timeout):
    session = None
    version = PROTOCOL
    deadline = time.monotonic()+timeout
    url = gateway + "/ai-mcp/streamable/mcp"

    def rpc(method, params, call_id=None):
        body = {"jsonrpc":"2.0","method":method,"params":params}
        headers = {"x-api-key":key,"Content-Type":"application/json","Accept":"application/json, text/event-stream"}
        if method!="initialize":
            headers["MCP-Protocol-Version"]=version
        if session:
            headers["Mcp-Session-Id"]=session
        if call_id is not None:
            body["id"]=call_id
        remaining=deadline-time.monotonic()
        if remaining<=0:
            raise TimeoutError
        req=Request(url,headers=headers,data=json.dumps(body).encode(),method="POST")
        with opener(req,timeout=remaining) as response:
            received=response.headers.get("Mcp-Session-Id")
            if call_id is None:
                return {}, received
            message=read_message(response,call_id)
            if not isinstance(message,dict) or message.get("id")!=call_id or not isinstance(message.get("result"),dict):
                raise ValueError("海纳 MCP 未完成评价调用")
            return message["result"],received

    handshake,session=rpc("initialize",{"protocolVersion":version,"capabilities":{},
                          "clientInfo":{"name":"PricePilot","version":"1.7.1"}},1)
    version=handshake.get("protocolVersion")
    if version not in ("2025-03-26",PROTOCOL,"2025-11-25"):
        raise ValueError("海纳 MCP 协议版本不兼容")
    rpc("notifications/initialized",{})
    catalog,_=rpc("tools/list",{},2)
    target=next((t for t in catalog.get("tools",[]) if isinstance(t,dict) and t.get("name")=="product_comment_search"),None)
    if not target:
        raise ValueError("这把密钥没有可用的商品评价工具")
    fields=target.get("inputSchema",{}).get("properties",{})
    field=next((f for f in ("query","product_query","keyword") if f in fields),None)
    if not field:
        raise ValueError("商品评价工具的参数暂不兼容")
    data,_=rpc("tools/call",{"name":target["name"],"arguments":{field:query}},3)
    if data.get("isError"):
        raise ValueError("海纳 MCP 评价工具返回失败")
    candidates=[data.get("structuredContent")]
    for part in data.get("content",[]):
        if isinstance(part,dict) and isinstance(part.get("text"),str):
            try: candidates.append(json.loads(part["text"]))
            except ValueError: pass
    for item in candidates:
        if isinstance(item,dict):
            for body in (item,item.get("data"),item.get("result")):
                if isinstance(body,dict) and isinstance(body.get("search_result"),list):
                    return parse(body,"review")
    raise ValueError("商品评价没有返回可核对出处的结构化结果")
