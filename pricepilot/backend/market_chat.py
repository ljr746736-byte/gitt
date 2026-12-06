"""Use marketplace evidence during the merchant's conversation."""
import re
from contextvars import copy_context
from concurrent.futures import ThreadPoolExecutor

REVIEW = re.compile(r"评价|评论|口碑|好评|差评|买家.{0,5}(?:说|反馈|觉得)|顾客都怎么说|(?:大家|买过的人|用户|买家).{0,4}(?:怎么说|吐槽|反馈)|有哪些槽点")
PRICE = re.compile(r"比[个下]?价|查价|同款|相似款|竞品|市场价|行情|查报价|(?:网上|淘宝|京东|别家|别人家|其他店|线上|市场上).{0,12}(?:多少|什么价|价格|怎么卖|卖几块)|(?:查|搜)[^，。！？;]{0,75}(?:报价|价格)|(?:网上|淘宝|京东).{0,8}(?:贵不贵|便宜吗)")
PRICING = re.compile(r"定价|试价|试卖价|卖多少|卖几块|卖多少钱|(?:元|块).{0,5}(?:贵不贵|太贵|贵吗|贵了|合适吗|值不值)|怎么卖|怎么定|报多少|卖.{0,12}(?:还是|或)|这[件款个].{0,7}(?:贵不贵|该卖多少钱|值不值)|算.{0,4}(?:售价|卖价)")
SKIP = re.compile(r"(?:别|不要|不用|先不|不必|不需要)(?:去|再|帮我)?(?:联网|查|搜|看评价|看评论|比价|参考)|只(?:按成本|看成本|算成本|算账)|(?:离线|断网)(?:算|测|分析)")
# These terms refine a known item. The query never includes shop costs or the chat transcript.
ATTRIBUTES = ("纯棉", "全棉", "速干", "亚麻", "真丝", "羊毛", "加绒", "女款", "男款", "童装", "宽松", "修身")
ALIASES = {"短袖":("短袖","t恤","t-shirt"), "T恤":("t恤","短袖","t-shirt")}

def request(text, focus, product, state, configured, model_plan=None):
    if SKIP.search(text):
        return None
    wants_reviews = bool(REVIEW.search(text))
    wants_prices = bool(PRICE.search(text) or focus == "market")
    deciding = bool(PRICING.search(text))
    code = str(product.get("style_code") or "")
    lookup_code = bool(configured and product.get("declared_unit_total") and not product.get("candidate_prices")
                       and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{4,24}", code) and code in text
                       and not re.search(r"只(?:保存|记录|登记|录入)|仅录入", text))
    waiting = state.get("market_waiting")
    prior = state.get("market_context") or {}
    retry = bool(prior and re.fullmatch(r"(?:麻烦|帮我)?(?:重新查|再查|再试|刷新)(?:一下|一次|一遍|看看)?[！!。？?]?",text.strip()))
    explicit = wants_reviews or wants_prices or bool(waiting) or retry
    if model_plan:
        if model_plan["kinds"]:
            explicit=True
            deciding=model_plan["deciding"]
        elif not (waiting or retry or explicit or lookup_code):
            return None
    if not explicit and not lookup_code and not (configured and deciding):
        return None
    name = product.get("name") or ""
    quoted = re.search(r"[「“\"]([^」”\"\n]{1,70})[」”\"]", text)
    labels = [word for word in ATTRIBUTES if word in text or word in (product.get("spec") or "")]
    words = [product.get("brand"), *labels, name, product.get("style_code"), product.get("spec")]
    query = " ".join(dict.fromkeys(str(x).strip() for x in words if x))[:160]
    named = re.search(r"(?:查(?:一下|一查|查)?|搜(?:一下|一搜)?|看看|看下)\s*([A-Za-z0-9一-龥][A-Za-z0-9一-龥 ._/-]{0,60}?)的(?:商品)?(?:评价|评论|口碑|报价|价格)", text)
    if named and (re.search(r"这[款个件]|同款|相似|进价|想卖|我|怎么|多少",named[1]) or named[1]=="商品"):
        named = None
    if quoted:
        query = quoted[1].strip()
    elif named:
        query = named[1].strip()
    elif waiting and not (wants_prices or wants_reviews) and not deciding and len(text.strip()) <= 70:
        query = text.strip(" 。！？").removeprefix("商品是").removeprefix("是")
    elif not labels and prior.get("name")==name and prior.get("identity")==[product.get("brand"),product.get("style_code"),product.get("spec")]:
        query = prior.get("query") or query
    subject=(model_plan or {}).get("subject","")
    if (subject and subject in text and not re.search(r"进价|进货成本|运费|想卖|我卖|采购成本|手机号|密码|密钥|[，。？！：；]",subject)
            and not re.search(r"\d{11,}|@|https?://|sk-",subject,re.I)):
        query=subject
    if lookup_code:
        query = code
    if re.search(r"进价|进货价|进货成本|手机号|密码|密钥|电话|@|\d{11,}",query) or re.search(r"(?i)sk-(?:proj-)?[a-z0-9_-]{12,}|https?://|[?&](?:token|key)=",query):
        query=""
    if not explicit and prior.get("query")==query:
        return None
    if lookup_code:
        kinds = ["product", "review"] if wants_reviews else ["product"]
    elif model_plan and model_plan["kinds"]:
        kinds=model_plan["kinds"]
    elif retry:
        kinds = prior["kinds"]
    elif waiting and not (wants_prices or wants_reviews):
        kinds = waiting["kinds"]
    else:
        kinds = (["product"] if wants_prices or deciding else []) + (["review"] if wants_reviews or (deciding and not wants_prices) else [])
    return {"query":query, "exact_code":code if lookup_code else "", "name":name, "identity":[product.get("brand"),product.get("style_code"),product.get("spec")],
            "kinds":kinds, "deciding":deciding, "refresh":retry or bool(re.search(r"重新查|再查|刷新|最新",text)),
            "explicit":explicit,"topics":[w for w in (model_plan or {}).get("topics",[]) if isinstance(w,str) and
            1<len(w)<=18 and w in text and re.fullmatch(r"[一-龥A-Za-z]+",w) and
            not re.search(r"电话|联系|密码|密钥|成本|进价|我|账号|姓名|住址",w)][:4]}

def _relevant(title, query, name):
    normalized = title.casefold().replace(" ","")
    terms = query.casefold().split()
    if name and name.casefold() in query.casefold():
        anchors = ALIASES.get(name, (name.casefold(),))
        if not any(a in normalized for a in anchors):
            return False
    elif not any(t in normalized for t in terms):
        return False
    return not (name in ("短袖","T恤") and re.search("衣架|收纳袋|洗衣袋|纸样|图纸|娃衣",title))

def answer(plan, fetch, product, *, public_fallback=False):
    query = plan["query"]
    if not query:
        return {"text":"你想查哪件商品？发品名或款号就行，我会在这里把结果列出来。","items":[]}
    kinds = plan["kinds"]
    with ThreadPoolExecutor(max_workers=max(1,len(kinds))) as pool:
        futures = {k:pool.submit(copy_context().run,fetch,query,k,plan["refresh"]) for k in kinds if k!="web"}
        results = {k:f.result() for k,f in futures.items()}
    paragraphs, cards = [], []
    needs_key = False
    for kind, result in results.items():
        label = {"product":"报价","review":"评价","deal":"优惠","basic":"商品资料"}[kind]
        if result.get("error") and not result.get("snapshot"):
            needs_key |= result.get("missing_key",False)
            if not result.get("missing_key"):
                paragraphs.append(label+"暂时没查到。"+result["error"])
            continue
        snap = result["snapshot"]
        if plan.get("exact_code"):
            code_parts = (re.escape(c) for c in plan["exact_code"] if c != "-")
            code_pattern = re.compile(r"(?<![a-z0-9])" + r"[\s-]*".join(code_parts) + r"(?![a-z0-9])", re.I)
            rows = [row for row in snap["offers"] if code_pattern.search(row["title"])]
        else:
            rows = [r for r in snap["offers"] if _relevant(r["title"],query,plan["name"])]
        stamp = snap["checked_at"]
        when = "历史记录" if result.get("cached") else "本次查询"
        if result.get("error"):
            paragraphs.append(label+"刷新失败，以下沿用历史记录。")
        if not rows:
            paragraphs.append(f"「{query}」的{when}里没有能核对来源的相关{label}。")
            continue
        if kind in ("product","deal"):
            rows=[r for r in rows if r.get("url")]
            if not rows:
                paragraphs.append("查到了报价，但没有可核对的商品链接。")
                continue
            # Compare like price labels only. Do not merge coupons, listings or duplicates into a market average.
            ordered = sorted(rows,key=lambda r:r["price"])
            examples = [ordered[0]] + ([ordered[-1]] if ordered[-1]["price"]!=ordered[0]["price"] else [])
            quotes = "、".join(f"{r['source']}{r['price_type']} {r['price']:g} 元" +
                              ("（"+(r.get("conditions") or "优惠资格待核对")+"）" if kind=="deal" else "") for r in examples)
            paragraphs.append(f"「{query}」可参考{len(rows)}条商品报价，{quotes}（{when}）。")
            if plan.get("exact_code"):
                paragraphs.append("报价标题匹配了款号，尺码、成色和优惠条件还要对照商品页。")
            candidates=product.get("candidate_prices") or []
            if kind=="product" and candidates and plan.get("name") and plan["name"].casefold() in query.casefold():
                high=max(candidates)
                if high>ordered[-1]["price"]:
                    paragraphs.append(f"{high:g} 元高于这批报价，先核对面料、件数和优惠，再决定加价部分顾客是否愿意付。")
                elif high>=ordered[0]["price"]:
                    paragraphs.append(f"{high:g} 元落在这批报价范围内，可以用小批试卖验证顾客是否愿意付。")
                else:
                    paragraphs.append(f"你的候选价都低于这批报价，先核对规格和费用，再考虑是否有提价空间。")
        elif kind=="basic":
            examples=rows[:2]
            paragraphs.append("海纳商品资料："+"；".join(r["title"]+" · "+(r.get("description") or r.get("brand") or "仅有型号名称") for r in examples)+"。")
        else:
            # Surface concerns alongside strengths where both exist.
            examples=[rows[0]]
            other=next((r for r in rows[1:] if r.get("type")!=rows[0].get("type")),None)
            if other: examples.append(other)
            paragraphs.append("相关商品的口碑资料提到"+"；".join(f"《{r['title']}》{r['point']}" for r in examples)+"。这些是参考商品的反馈。")
            points=" ".join(r["point"] for r in examples)
            if re.search("偏小|偏大|尺码|版型",points):
                paragraphs.append("给你的试卖建议是先标出实测尺寸，记录没成交的人是嫌贵还是尺码不合，再决定是否降价。")
            elif re.search("掉色|起球|缩水|透光|太透",points):
                paragraphs.append("先拿一件样衣核对这个问题，再决定是否按较高档试卖。")
        for r in examples:
            cards.append({"kind":kind,"title":r["title"],"detail":(r["point"] if kind=="review" else r.get("description","") if kind=="basic" else f"{r['price_type']} ¥{r['price']:g}"),
                          "source":r.get("source") or snap["provider"],"url":r.get("url",""),"checked_at":stamp,"cached":bool(result.get("cached")),
                          "conditions":r.get("conditions","")})
    if needs_key and not public_fallback:
        paragraphs.append("共享比价服务暂不可用。可以稍后重查，本机试算仍可使用。")
    return {"text":"\n".join(paragraphs), "items":cards, "needs_key":needs_key and not public_fallback,"optional_key":needs_key and public_fallback,
            "missing":[k for k in kinds if not any(row["kind"]==k for row in cards)]}
