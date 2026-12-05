"""Public Haina gateway contract used by both device apps."""
import json
import re
import uuid
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from backend.price_history import cny_amount
from backend import haina_mcp

PROVIDER = "什么值得买·海纳"
GATEWAY = "https://gw-openapi.zhidemai.com"
PATHS = {"product": "/product/v1", "deal": "/hj-search/discount/v2", "basic": "/kg_basic/api/v1/search", "review": "/kg_comment/api/v1/search"}
HTTP_HINTS = {
    401: "海纳没有接受这把密钥。请复制完整的海纳 API Key，重新填写。",
    402: "海纳报告可用额度不足。请查看海纳控制台的额度和使用统计。",
    403: "海纳拒绝了这项请求。请检查对应接口的 API 权限及密钥状态。",
    429: "海纳已限制本次调用。请稍后重试，并查看控制台的频率和额度。",
}


class HainaError(Exception):
    pass


class PermissionDenied(HainaError):
    pass


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_open = build_opener(_NoRedirect()).open


def _text(value, limit=200):
    if isinstance(value, str):
        return value.strip()[:limit]
    return ""


def _link(value):
    url = _text(value, 3000)
    try:
        parsed = urlsplit(url)
        if parsed.scheme in ("https", "http") and parsed.hostname and not parsed.username and not parsed.password:
            return url
    except ValueError:
        pass
    return ""


def _condition(row):
    notes = []
    for field in ("coupon", "activity", "product_buy_step", "promotional_info"):
        val = row.get(field)
        if isinstance(val, list):
            val = "、".join(x for x in val if isinstance(x, str))
        note = _text(val, 280)
        if note:
            notes.append(note)
    return " / ".join(notes)[:400]


def _quotes(rows, kind):
    offers = []
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        title = _text(row.get("title"))
        page = cny_amount(row.get("page_price"))
        reference = cny_amount(row.get("price"))
        deal = cny_amount(row.get("digital_price"))
        if kind == "deal":
            amount = deal or reference
            label = "爆料优惠价"
        else:
            amount = page or reference
            label = "页面标价" if page else "商品参考价"
        if not title or amount is None:
            continue
        url = _link(row.get("direct_link")) or _link(row.get("url"))
        mall = _text(row.get("mall_name")) or "商城未标注"
        shop = _text(row.get("shop_name"))
        identity = (mall, url or (shop, title), amount)
        if identity in seen:
            continue
        seen.add(identity)
        offers.append({"title": title, "source": mall, "shop": shop, "url": url, "price": amount,
                       "price_type": label, "page_price": page, "conditions": _condition(row),
                       "published_at": _text(row.get("pubdate")), "brand": _text(row.get("brand_name"))})
    return offers


def _reviews(entities):
    rows = []
    seen = set()
    for item in entities:
        if not isinstance(item, dict) or not isinstance(item.get("entity_comments"), list):
            continue
        title = _text(item.get("entity_name"))
        for comment in item["entity_comments"]:
            if not title or not isinstance(comment, dict):
                continue
            point = _text(comment.get("attribute_value"))
            links = comment.get("list_link")
            if not point or not isinstance(links, list):
                continue
            source = next((link for link in links if isinstance(link, dict) and _link(link.get("link"))), None)
            if not source or (title, point) in seen:
                continue
            seen.add((title, point))
            rows.append({"title": title, "type": _text(comment.get("attribute_name")),
                         "dimension": _text(comment.get("dimension")), "point": point,
                         "source": _text(source.get("title")) or "海纳收录文章", "url": _link(source["link"])})
    return rows


def parse(data, kind):
    if not isinstance(data, dict):
        raise HainaError("海纳响应格式异常，本次没有保存。")
    if kind in ("basic", "review"):
        if data.get("success") is not True or not isinstance(data.get("search_result"), list):
            code = str(data.get("error_code", ""))
            if code == "403":
                raise PermissionDenied(HTTP_HINTS[403])
            if code in {str(v) for v in HTTP_HINTS}:
                raise HainaError(HTTP_HINTS[int(code)])
            raise HainaError("查询未成功，请核对对应接口权限或稍后再试。")
        if kind == "review":
            return _reviews(data["search_result"])
        return [{"title": _text(r.get("entity_name")), "brand": _text(r.get("brand")),
                 "description": _text(r.get("entity_description"), 500)}
                for r in data["search_result"] if isinstance(r, dict) and _text(r.get("entity_name"))]
    code = str(data.get("error_code", ""))
    if code != "0":
        if code.isdigit() and int(code) in HTTP_HINTS:
            raise HainaError(HTTP_HINTS[int(code)])
        label = code if re.fullmatch(r"[0-9-]{1,10}", code) else "未知"
        raise HainaError(f"海纳未完成查询（业务码 {label}）。请检查该接口的权限、额度和使用统计。")
    envelope = data.get("data")
    if not isinstance(envelope, dict) or not isinstance(envelope.get("rows"), list):
        raise HainaError("海纳响应缺少商品列表，本次没有保存。")
    return _quotes(envelope["rows"], kind)


def lookup(key, query, kind, *, timeout=30):
    if kind not in PATHS:
        raise ValueError("请选择已开通的海纳接口")
    from backend.shared_service import Service, Unavailable
    if isinstance(key, Service):
        try:
            return key.call("market", {"query":query,"kind":kind})
        except Unavailable as exc:
            raise HainaError(str(exc)) from None
    if not key:
        raise ValueError("共享比价服务暂未启用。")
    body = ({"query": query} if kind in ("basic", "review") else
            {"product_query": query, "request_from": "haina", "question_id": uuid.uuid4().hex})
    req = Request(GATEWAY + PATHS[kind], method="POST", data=json.dumps(body).encode(),
                  headers={"Content-Type": "application/json", "Accept": "application/json", "x-api-key": key})
    try:
        with _open(req, timeout=timeout) as response:
            raw = response.read(8 * 1024 * 1024 + 1)
        if len(raw) > 8 * 1024 * 1024:
            raise HainaError("海纳结果过大，请输入更具体的商品名或款号。")
        return parse(json.loads(raw), kind)
    except PermissionDenied:
        if kind == "review":
            return _review_tool(key,query,timeout)
        raise
    except HTTPError as exc:
        if kind=="review" and exc.code==403:
            return _review_tool(key,query,timeout)
        raise HainaError(HTTP_HINTS.get(exc.code, f"海纳返回 HTTP {exc.code}，请稍后重试。")) from None
    except (TimeoutError, URLError, HTTPException, OSError):
        raise HainaError("未能连上海纳或请求超时，请检查网络后重试。") from None
    except (UnicodeError, json.JSONDecodeError):
        raise HainaError("海纳响应无法解析，本次没有保存。") from None

def _review_tool(key, query, timeout):
    try:
        return haina_mcp.reviews(key,query,_open,GATEWAY,parse,timeout)
    except HTTPError as exc:
        if exc.code==403:
            raise HainaError("商品评价 API 和 MCP 均未获授权，请核对海纳的商品评论权限。") from None
        raise HainaError(HTTP_HINTS.get(exc.code,"海纳 MCP 评价查询失败。")) from None
    except (OSError,HTTPException):
        raise HainaError("评价 API 拒绝访问，海纳 MCP 暂未连通。") from None
    except (TypeError,ValueError,AttributeError):
        raise HainaError("评价 API 拒绝访问，海纳 MCP 未返回可核对的评价。") from None
