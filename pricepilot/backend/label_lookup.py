"""Find public product references from the identifiers on a selected label."""
import json
import re
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from urllib.parse import urlsplit

from backend import gpt_dialogue, site_research
from backend.field_evidence import valid_gtin
from backend.shared_service import Service, chat_time_budget


def fields_for_search(fields):
    if not isinstance(fields, dict):
        raise ValueError("缺少商品标识")
    result = {}
    for key in ("brand", "name", "style_code", "spec"):
        value = fields.get(key)
        if not isinstance(value, str):
            continue
        value = value.strip()
        if (0 < len(value) <= 80 and not re.search(
                r"[\x00-\x1f@]|https?://|电话|手机号|联系人|地址|采购价|进价|密码|密钥|\d{11,}|sk-", value, re.I)):
            result[key] = value
    code = valid_gtin(fields.get("barcode"))
    if code:
        result["barcode"] = code
    return result


def public_link(url):
    if not isinstance(url, str) or len(url) > 2000 or re.search(r"[\s\\]", url):
        return False
    try:
        parts = urlsplit(url)
        return bool(parts.scheme == "https" and parts.hostname and "." in parts.hostname
                    and not parts.username and not parts.password and parts.port in (None, 443)
                    and re.fullmatch(r"[a-z0-9.-]*[a-z]{2,}", parts.hostname)
                    and not parts.hostname.endswith((".local", ".localhost", ".internal")))
    except ValueError:
        return False


def catalog_json(url):
    request = Request(url, headers={"User-Agent":"PricePilot/1.7 (github.com/ljr746736-byte/gitt)"})
    try:
        with urlopen(request, timeout=5) as response:
            return json.loads(response.read(65536))
    except HTTPError as exc:
        if exc.code == 404:
            return {}
        raise


def book_record(code):
    data = catalog_json("https://openlibrary.org/isbn/" + code + ".json")
    if code not in (data.get("isbn_13") or []) or not isinstance(data.get("title"), str):
        return None
    pages = data.get("number_of_pages")
    return {"name":data["title"][:80], "brand":"", "spec":f"{pages} 页" if type(pages) is int and pages>0 else "",
            "source":"Open Library", "url":"https://openlibrary.org/isbn/"+code, "barcode":code}


def food_record(code):
    data = catalog_json("https://world.openfoodfacts.org/api/v2/product/" + code +
                        ".json?fields=code,product_name,brands,quantity")
    product = data.get("product") or {}
    name = product.get("product_name")
    if data.get("status") != 1 or product.get("code") != code or not isinstance(name, str) or not name.strip():
        return None
    return {"name":name.strip()[:80], "brand":str(product.get("brands") or "")[:80],
            "spec":str(product.get("quantity") or "")[:80], "url":"https://world.openfoodfacts.org/product/" + code,
            "source":"Open Food Facts", "barcode":code}


def web_lookup(query, credentials):
    if isinstance(credentials[0], Service):
        return site_research.shared(credentials, "label_search", {"query":query})
    if not credentials[0]:
        raise gpt_dialogue.ProviderError("联网查询暂未连接")
    body = {"model":credentials[1], "store":False, "tools":[{"type":"web_search"}],
            "tool_choice":"required", "input":[{"role":"developer","content":
            "按给出的商品标识搜索官网、制造商、零售商等公开页面。只返回能对应商品的资料，一条一行并附网页引用。"
            "列明型号、规格；如有标价，保留币种、数量和活动条件。仅类似款须明确写出差异。不要猜测缺失信息，最多三条。"},
            {"role":"user","content":query}]}
    response = gpt_dialogue.submit(body,credentials,timeout=11)
    return site_research.cited_lines(response, accept_url=public_link)


def catalog(barcode):
    code = valid_gtin(barcode)
    if not code:
        raise ValueError("条码校验未通过")
    book = len(code)==13 and code.startswith(("978","979"))
    try:
        record = book_record(code) if book else food_record(code)
    except (OSError, HTTPException, ValueError, TypeError, AttributeError):
        return {"items":[], "note":"条码目录暂时连不上"}
    if not record:
        return {"items":[], "note":"图书目录未收录此书号" if book else "食品目录未收录此条码"}
    item = {"title":record["name"], "detail":" · ".join(filter(None,[record["brand"],record["spec"]])),
            "source":record["source"], "url":record["url"], "match":"条码一致", "fields":record}
    return {"items":[item], "note":""}


def lookup(fields, market, credentials):
    identity = fields_for_search(fields)
    code = identity.get("barcode")
    if not any(identity.get(k) for k in ("barcode","name","style_code")):
        return {"items":[], "query":"", "note":"照片上还没有可查询的商品名、型号或条码。可重拍正面或条码面。"}
    items, notes = [], []
    query = " ".join(dict.fromkeys(identity[k] for k in ("brand","name","style_code","spec") if identity.get(k)))[:160] or code
    with chat_time_budget(6):
        found = market(query, "product", False)
    if found.get("error"):
        notes.append("海纳报价暂未更新")
    snapshot = found.get("snapshot") or {}
    terms = [identity.get(k,"").casefold().replace(" ","") for k in ("name","style_code","barcode")]
    for offer in snapshot.get("offers", []):
        title = str(offer.get("title",""))
        if not any(t and t in title.casefold().replace(" ","") for t in terms):
            continue
        price = offer.get("price")
        if not public_link(offer.get("url")) or price is None:
            continue
        detail = f"{offer.get('price_type') or '页面报价'} ¥{price:g} " + str(offer.get("conditions") or "")
        items.append({"title":title, "detail":detail.strip() + (" · 历史记录" if found.get("cached") else ""),
                      "source":offer["source"], "url":offer["url"], "match":"候选报价，需核对规格"})
        if len(items) >= 5: break
    if not any(item["match"].startswith("候选报价") for item in items):
        try:
            with chat_time_budget(12):
                lines = web_lookup((query+" "+code)[:160] if code and query != code else query, credentials)
            for line in lines:
                for source in line["sources"][:1]:
                    if public_link(source["url"]):
                        items.append({"title":source["title"], "detail":line["text"], "source":urlsplit(source["url"]).hostname,
                                      "url":source["url"], "match":"公开网页参考，需核对型号"})
        except (ValueError, gpt_dialogue.ProviderError, OSError):
            notes.append("公开网页查询暂不可用")
    if not items and not notes:
        notes.append("此次没有找到可核对的同款资料，可补拍型号或条码再查")
    if items and not any("报价" in i["match"] for i in items):
        notes.append("尚无经核对的同款售价")
    return {"items":items, "query":query, "note":"。".join(notes)}
