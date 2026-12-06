"""Stateful shop-owner dialogue for the standalone PricePilot entry point."""
from __future__ import annotations
import hashlib
import json, re, sqlite3, uuid
from pathlib import Path
from datetime import datetime, timezone
from copy import deepcopy
from threading import Lock
from backend import price_decision, declared_cost, shop_portfolio, shop_competition, merchant_decisions, photo_proof, team_cost, price_poll, field_evidence, team_contract, retail_evidence, sales_questions, market_chat, site_research, research_activity as activity
from backend import store_dialogue as store, gpt_dialogue as gpt, shop_questions, dialogue_state as slots, dialogue_report

_SESSION_LOCKS = [Lock() for _ in range(32)]

DB_PATH = Path(__file__).resolve().parent.parent / "private" / "agent_sessions.sqlite3"

_AMOUNT = r"\d+(?:\.\d{1,2})?"
_UNIT_QUESTION = re.compile(r"(?:每1?件|1件)(?:各|分别)?(?:还|能)?(?:剩|留|赚)(?:下)?多少(?:钱|元)?")
_FEE_CHANGE = re.compile(rf"(?:平台|渠道)?抽成(?:从{_AMOUNT}%(?:改成|改为|调到|调至)|改成|改为)({_AMOUNT})%")
_MATH_FACT = re.compile(
    rf"(?:每件)?(?:进价|进货价|包装费?|运费){_AMOUNT}元|(?:渠道|平台)?抽成{_AMOUNT}%|"
    rf"(?:想卖|卖|售价){_AMOUNT}元?(?:(?:或(?:者)?|还是|和){_AMOUNT}元?)?"
)

def _local_arithmetic(text, product):
    """Only skip providers when the whole request is a supported piece of arithmetic."""
    if not product.get("candidate_prices") or any(product.get(k) is None for k in
            ("unit_cost", "other_variable_cost", "fee_rate_pct")):
        return False
    if product.get("coupon") or "invalid_fee" in product:
        return False
    clean = re.sub(r"\s+", "", store.normalize(text))
    clean = re.sub(r"(?<=\d)块(?:钱)?", "元", clean)
    parts = [p for p in re.split(r"[,。;!?]+", clean) if p]
    if not parts:
        return False
    change = _FEE_CHANGE.fullmatch(parts[0])
    if change and float(change[1]) < 100 and parts[1:] in (["再算一次"], ["其他不变", "再算一次"]):
        return True
    if not _UNIT_QUESTION.fullmatch(parts[-1]):
        return False
    # A product name can prefix the first fact, e.g. “短袖进价12元”.
    if len(parts) > 1 and product.get("name"):
        parts[0] = parts[0].removeprefix(product["name"])
    return all(_MATH_FACT.fullmatch(p) for p in parts[:-1])

def _now():
    return datetime.now(timezone.utc).isoformat()

def _extract(text: str, state: dict) -> dict:
    data = dict(state.get("product", {}))
    text_clean=text.strip()
    data.setdefault("unknown_fields", [])
    # Clean legacy parser artifacts that may have been stored as literal unknown labels.
    if data.get("brand") in {"未知","暂时未知","没有品牌","不详"}:
        data.pop("brand", None)
        if "brand" not in data["unknown_fields"]: data["unknown_fields"].append("brand")
    if data.get("style_code") in {"未知","暂时未知","厂家款号暂时未知","不详"}:
        data.pop("style_code", None)
        if "style_code" not in data["unknown_fields"]: data["unknown_fields"].append("style_code")
    # Explicitly unknown brand/style should remain null, not be captured as literal values.
    brand_unknown = bool(re.search(r"(?:没有品牌|无品牌|品牌(?:暂时)?未知|品牌不详)", text_clean))
    style_unknown = bool(re.search(r"(?:厂家款号|款号|货号|SKU)(?:暂时)?未知|没有(?:厂家)?款号", text_clean, re.I))
    if brand_unknown:
        data.pop("brand", None)
        if "brand" not in data["unknown_fields"]: data["unknown_fields"].append("brand")
    if style_unknown:
        data.pop("style_code", None)
        if "style_code" not in data["unknown_fields"]: data["unknown_fields"].append("style_code")

    # Parse positive unit-cost statements such as “每件还有20元包装和运输费用”.
    other_cost_patterns = [
        r"每件(?:还有|另有|增加|包含)?\s*(\d+(?:\.\d+)?)\s*元\s*(?:的)?(?:包装|运输|运费|物流|其他变动成本)",
        r"(?:其他变动成本|其他成本|包装费|运费|单件其他成本)\s*(?:每件|单件)?\s*(?:是|为|约|[:：])?\s*(\d+(?:\.\d+)?)\s*元?",
    ]
    if any(term in text_clean for term in ["没有其他成本","没有其他变动成本","无其他成本","没有运费和包装","暂时没有其他成本"]):
        data["other_variable_cost"] = 0.0
        data.setdefault("_sources", {})["other_variable_cost"] = "user_confirmed_zero"
    else:
        for pattern in other_cost_patterns:
            m = re.search(pattern, text_clean)
            if m:
                data["other_variable_cost"] = float(m.group(1))
                data.setdefault("_sources", {})["other_variable_cost"] = "user_input"
                break

    patterns = {
        "unit_cost": r"(?:拿货价|进货价|进价|成本价|(?<!其他)(?<!变动)(?<!固定)(?<!分摊)(?<!总)(?<!综合)(?<!全部)成本)\s*(?:是|为|约|[:：])?\s*(\d+(?:\.\d+)?)\s*元?",
        "quantity": r"(?:进了|进货|数量|件数|库存)\s*(\d+)\s*(?:件|套|个)?",
        "reference_price": r"(?:当前售价|参考售价|现在卖|售价)\s*(?:是|为|约|[:：])?\s*(\d+(?:\.\d+)?)\s*元?",
    }
    for key, pattern in patterns.items():
        m = re.search(pattern, text)
        if m:
            data[key] = float(m.group(1)) if key != "quantity" else int(m.group(1))
            data.setdefault("_sources", {})[key] = "user_input"
    if not brand_unknown:
        brand = re.search(r"(?:品牌|牌子)\s*(?:是|为|叫|[:：])?\s*([\w\u4e00-\u9fff-]{2,30})", text)
        if brand and brand.group(1) not in {"未知","不详","没有"}:
            data["brand"] = brand.group(1)
            data.setdefault("_sources", {})["brand"] = "user_input"
            data["unknown_fields"] = [x for x in data["unknown_fields"] if x != "brand"]
    if not style_unknown:
        style = re.search(r"(?:款号|货号|SKU)\s*(?:是|为|叫|[:：])?\s*([\w-]{2,40})", text, re.I)
        if style and style.group(1) not in {"未知","不详"}:
            data["style_code"] = style.group(1)
            data.setdefault("_sources", {})["style_code"] = "user_input"
            data["unknown_fields"] = [x for x in data["unknown_fields"] if x != "style_code"]
    clothing_terms=["羽绒服","夹克","卫衣","T恤","衬衫","裤子","裙子","外套","大衣"]
    if any(term in text for term in clothing_terms):
        data["name"]=next(term for term in clothing_terms if term in text)
        data["category"]="服装"
        data.setdefault("_sources", {})["name"]="user_input"
    if not data.get("name") and text.strip():
        # retain natural-language product description; do not infer missing specs
        data["description"] = text[:500]
    return data

def _missing(product: dict) -> list[str]:
    questions=[]
    if not product.get("name"): questions.append("这件商品具体是什么品类或名称？")
    if product.get("unit_cost") is None: questions.append("每件进货价是多少？")
    if not product.get("quantity"): questions.append("这次进货多少件？")
    unknown=set(product.get("unknown_fields", []))
    if not product.get("brand") and not product.get("style_code") and not {"brand","style_code"}.issubset(unknown):
        questions.append("有品牌或厂家款号吗？没有也可以回答暂时未知。")
    if product.get("other_variable_cost") is None and "other_variable_cost" not in unknown:
        questions.append("每件还有运费、包装等其他变动成本吗？没有可填0。")
    return questions[:3]

def _connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn=sqlite3.connect(DB_PATH)
    conn.execute("""CREATE TABLE IF NOT EXISTS sessions(
      session_id TEXT PRIMARY KEY, state_json TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""")
    return conn

def load_session(session_id: str) -> dict:
    with _connect() as c:
        row=c.execute("SELECT state_json FROM sessions WHERE session_id=?",(session_id,)).fetchone()
    if row: return json.loads(row[0])
    return {"product":{},"history":[],"status":"intake"}

def save_session(session_id: str, state: dict):
    now=_now()
    with _connect() as c:
        original = state.pop("_team_original", None)
        if original is not None:
            c.execute("CREATE TABLE IF NOT EXISTS team_originals(session_id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
            c.execute("INSERT OR REPLACE INTO team_originals VALUES (?,?)", (session_id,json.dumps(original,ensure_ascii=False)))
        proof=state.pop("_pending_photo",None)
        if proof:
            photo_proof.save(c,session_id,proof)
        c.execute("INSERT INTO sessions VALUES(?,?,?,?) ON CONFLICT(session_id) DO UPDATE SET state_json=excluded.state_json,updated_at=excluded.updated_at",
                  (session_id,json.dumps(state,ensure_ascii=False),now,now))

def set_market_reference(sid, reference, match=None):
    if not isinstance(sid, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", sid):
        raise ValueError("请先打开一次定价会话")
    with _SESSION_LOCKS[hash(sid) % len(_SESSION_LOCKS)]:
        state = load_session(sid)
        if reference is None:
            state.pop("market_reference", None)
            state.get("field_evidence",{}).pop("quotes",None)
        else:
            state["market_reference"] = reference
            if match is not None:
                field_evidence.add_quote(state.setdefault("field_evidence",{}),reference,match)
        save_session(sid, state)
        return _turn(sid, "", "refresh_evidence" if match is not None or state.get("field_evidence") else "resume", {})


def _grounded(change, text):
    field = change.get("field")
    quote, value = change.get("quote"), change.get("value")
    if not isinstance(field, str) or field not in gpt.FIELDS or not isinstance(value, str):
        return False
    if not isinstance(quote, str) or not quote.strip() or quote not in text:
        return False
    if value.lower() in {"unknown", "未知", "暂时未知", "不清楚"}:
        return bool(re.search(r"未知|不清楚|不知道|不确定|撤回|记错|跳过", quote))
    if field in {"name", "style_code", "brand"}:
        return value.strip().casefold() in quote.casefold()
    if field == "goal":
        return True
    digits = re.findall(r"-?\d+(?:\.\d+)?", store.normalize(quote))
    parts = value.replace("，", ",").split(",")
    try:
        amounts = [float(n) for n in parts]
        if amounts == [0] and field == "purchases" and re.search(r"没人买|零成交|零单|没有成交|无人购买|没人成交",quote):
            return True
        if not digits:
            return amounts == [0] and bool(re.search(r"无|没有|免|零", quote))
        return all(n in [float(d) for d in digits] for n in amounts)
    except ValueError:
        return False


def _turn(sid, text, action, extra, market_lookup=None, market_enabled=False, knowledge=None):
    state = load_session(sid)
    migrating = "field_states" not in state
    ledger = slots.initialize(state)
    migrated_inventory = team_contract.migrate_purchase_quantity(state)
    if (migrating or migrated_inventory) and state.get("history"):
        # Rebuild old unlabelled reports before showing the restored session.
        old_inputs = slots.effective(state["product"],ledger)
        old_block = shop_questions.blocking_question(old_inputs)
        if not old_block and all(old_inputs.get(k) is not None for k in slots.CORE[:4]):
            restored = store.report(old_inputs,{})
            restored["kind"]="calculated"
        else:
            limit=f"{slots.LABELS[old_block[0]]}待核实。" if old_block else ""
            restored=dialogue_report.conditional(old_inputs,limit)
        state["last_report"]=dialogue_report.annotate(restored,ledger)
        save_session(sid,state)
    credentials = gpt.settings()
    key, model, _ = credentials
    initial = "团队定价服务 · 发送问题时连接" if key else "本机试算 · 共享服务暂未启用"
    if action == "message" and "request_id" in extra:
        request_id = extra["request_id"]
        if not isinstance(request_id, str) or not re.fullmatch(r"[a-f0-9]{32}", request_id):
            raise ValueError("消息编号无效")
        receipts = state.setdefault("message_receipts", {})
        fingerprint = hashlib.sha256(text.encode("utf-8")).hexdigest()
        if request_id in receipts:
            if receipts[request_id] != fingerprint:
                raise ValueError("消息编号已用于另一条问题")
            action = "resume"
        else:
            # Written atomically with the answer, under the existing session lock.
            if len(receipts) >= 32:
                del receipts[next(iter(receipts))]
            receipts[request_id] = fingerprint
    if action == "feedback":
        index, verdict = extra.get("turn"), extra.get("rating")
        entries = state.get("history", [])
        if type(index) is not int or not 0 <= index < len(entries) or entries[index]["role"] != "assistant":
            raise ValueError("请选择这次会话中的一条回答")
        if verdict not in ("helpful","missed"):
            raise ValueError("请选择有帮助或没答到")
        entries[index]["feedback"] = verdict
        save_session(sid, state)
    if action in {"resume", "reset", "feedback"}:
        report = state.get("last_report")
        return {"session_id": sid, "state": state, "ready": bool(report), "report": report,
                "reply": "", "mode": "idle", "model_status": initial}

    if action == "portfolio" or (action == "message" and (shop_portfolio.requested(text) or (state.get("history") and state["history"][-1].get("portfolio") and re.search(r"固定(?:现金)?(?:支出|成本|开销)",text)))):
        saved = state.get("shop_portfolio")
        draft, complete = (extra, True) if action == "portfolio" else shop_portfolio.from_message(text,saved)
        summary = None
        if complete:
            try:
                reply, summary = shop_portfolio.evaluate(draft)
            except ValueError as error:
                if action == "portfolio":
                    raise
                reply = str(error)
                state["portfolio_draft"] = draft
            else:
                state["shop_portfolio"] = {"inputs":draft, "reply":reply, "summary":summary}
                state.pop("portfolio_draft",None)
            if action == "portfolio":
                text = "按我核对的商品组合，算整店每月的保本营业额。"
        elif draft:
            state["portfolio_draft"] = draft
            reply = "已把能识别的商品和金额填入表中。点「核对商品组合」补齐其余数据，就能算保本营业额。"
        elif saved and not state.get("portfolio_draft") and not re.search(r"改|换|调整|新|[0-9０-９]", text):
            reply = saved["reply"]
            summary = saved.get("summary")
        else:
            reply = "可以一起算。请核对每月固定支出、各款售价、整件成本和抽成，再选实际营业额或估计占比。"
        state["history"].extend([{"role":"user","text":text,"at":_now()},
                                 {"role":"assistant","text":reply,"at":_now(),"portfolio":True,"portfolio_summary":summary}])
        save_session(sid, state)
        return {"session_id":sid, "state":state, "report":state.get("last_report"),
                "ready":bool(state.get("last_report")), "reply":reply, "mode":"local", "model_status":initial}

    saved_only=bool(knowledge and action=="message" and re.search(r"知识库|上次查(?:过|到|的)|以前查(?:过|到|的)|之前查(?:过|到|的)",text)
                    and not re.search(r"再查|重新|也查|现在|今天|最新",text))
    if action == "message":
        shop_questions.restore_label(state["product"],state.get("history",[]))
    product = deepcopy(state.get("product", {}))
    if saved_only:
        query=(_extract(text,{"product":{}}).get("name") or product.get("name") or "")
        quoted=re.search(r"[「“\"]([^」”\"\n]{1,70})[」”\"]",text)
        if quoted: query=quoted[1]
        found=knowledge.find(query)[:6] if query else []
        activity.emit("读取本机商品知识库",f"{query} · {len(found)} 条")
        lines=[]
        for row in found:
            line=row["checked"][:10]+" · "+row["description"]+"（"+row["source"]+"）"
            lines.append({"text":line,"sources":[{"title":"原始来源","url":row["url"]}] if row["url"] else []})
        reply="以前查到的资料（按当时的查询时间）\n"+"\n".join(r["text"] for r in lines) if lines else ("知识库里还没有这件商品的记录。" if query else "想查知识库里的哪件商品？可以把商品名放在「」里。")
        state.setdefault("history",[]).extend([{"role":"user","text":text,"at":_now()},
             {"role":"assistant","text":reply,"at":_now(),"mode":"rules","market":{"items":[],"citations":lines},
              "activity":list(activity.current().events) if activity.current() else []}])
        save_session(sid,state)
        report=state.get("last_report")
        return {"session_id":sid,"reply":reply,"state":state,"report":report,"ready":bool(report),
                "mode":"rules","model_status":"本轮读取本机知识库"}
    history = state.setdefault("history", [])
    active = state.get("active_field")
    choices, analyze, facts = slots.parse(text,active)
    detail = shop_questions.product_detail_reply(product, text) if action == "message" else ""
    if detail:
        # The merchant is reading an existing item. The question is not a new product description.
        choices, analyze, facts = {}, False, ""
    revision = store.cost_revision(text, product) if action == "message" else None
    if revision:
        choices, analyze, facts = {}, False, ""
        if not revision.get("issue") and not revision["trial"]:
            store.assign(product, revision["field"], revision["amount"], "user_input", text)
            if "parts" in revision:
                product["_expense_parts"] = revision["parts"]
    merchant_question = merchant_decisions.parse(text) if action == "message" else None
    if action == "message" and not merchant_question:
        prior = (state.get("last_report") or {}).get("business_answer", {})
        merchant_question = merchant_decisions.revise_trial(text, prior)
        if not merchant_question and re.fullmatch(
                r"(?:那|所以)?(?:到底|直接说|请问)?(?:卖多少(?:钱)?|定多少(?:钱)?|为什么(?:要)?这样定价|为什么(?:不降价)?|为啥(?:不降价)?)[？?。！\s]*", text):
            last_question = next((t["text"] for t in reversed(history) if t["role"] == "user"), "")
            previous = prior or merchant_decisions.parse(last_question) or {}
            if previous.get("type") == "volume_threshold":
                merchant_question = {k: previous[k] for k in ("type","old","units","new")}
    business = merchant_question or (sales_questions.parse(text) if action == "message" else None)
    hypothetical = merchant_decisions.hypothetical_coupon(text, bool(product.get("coupon"))) if action == "message" else None
    if hypothetical:
        # Only the clause describing actual settlement can change the product ledger.
        choices, analyze, facts = slots.parse(hypothetical[0], active)
    if not business and action == "message" and re.search(r"再算(?:一次|一遍)|重新算|门槛呢",text) and not re.search(r"每件|单件",text):
        prior = (state.get("last_report") or {}).get("business_answer", {})
        if prior.get("type") == "volume_threshold":
            merchant_question = business = {k: prior[k] for k in ("type", "old", "units", "new")}
    if not business and action == "message" and re.fullmatch(
            r"(?:那|所以)?(?:明天|接下来|如果判断错了).{0,20}(?:改什么|怎么做|改回来|恢复原价)[？?。！ ]*",text):
        prior = (state.get("last_report") or {}).get("business_answer", {})
        if prior.get("type") in {"volume_threshold","stock_intent","observed_trial","fit_feedback"}:
            merchant_question = business = prior
    if business and business["type"] != "fit_feedback":
        # Extract other explicit facts but keep scenario and survey numbers outside the product record.
        pieces = re.split(r"[，,。；;！？?!]",facts)
        facts = "，".join(p for p in pieces if re.search(r"进价|进货成本|包装|运费|库存|手续费|抽成|至少.{0,2}留|走量|优先成交|优先利润|优先单件贡献",p)
                        and not sales_questions.VOLUME_PAIR.search(p))
    if action=="analyze" or analyze:
        state["analysis_requested"]=True
        if active and ledger[active]["status"]=="pending" and active not in choices and not facts:
            choices[active]=("unknown","skipped",text or "运行分析")
    pending = [active] if active and not choices and not analyze else []
    focus, guidance, actual_model = None, "", None
    research = {}
    model_failure = None
    mode, status = "rules", ("本轮按已知资料在本机处理" if key else initial)
    evidence = state.get("field_evidence", {})
    last_answer = (state.get("last_report") or {}).get("business_answer", {})
    decision_followup = (action == "message" and last_answer.get("type") == "price_decision"
                         and bool(price_decision.FOLLOW_UP.fullmatch(text)))
    decision_requested = action == "analyze" or decision_followup or (action == "message" and bool(price_decision.REQUEST.search(text)))
    if last_answer.get("type") == "price_decision" and action in ("capture", "observation", "remove_observation", "shop_record"):
        decision_requested = True
    decision_poll = None
    label = ""
    if action in ("capture","contract","shop_record","competition","observation","remove_observation"):
        evidence = state.setdefault("field_evidence",{})
        if action=="contract":
            label=team_contract.confirm(product,evidence,extra)
            state["_team_original"] = extra["payload"] if evidence["team_import"].get("cost_basis") else {}
        elif action=="competition":
            evidence["competition_assumptions"]=extra
            label="按这件商品的条件，比较两档售价的竞争情景"
        elif action=="shop_record":
            label=retail_evidence.add_manual(evidence,extra)
        elif action=="capture":
            label=field_evidence.capture(product,evidence,extra)
            if extra.get("photo"):
                photo_id,mime,raw,metadata=photo_proof.prepare(extra["photo"],extra["source"],extra["fields"],
                                                         extra.get("raw_text"),extra.get("original"))
                photos=evidence.setdefault("photos",[])
                if metadata not in photos:
                    if len(photos)>=30:
                        raise ValueError("当前商品已保存 30 张照片凭证")
                    photos.append(metadata)
                state["_pending_photo"]=(photo_id,mime,raw)
        elif action=="observation":
            label=field_evidence.observation(evidence,extra)
        else:
            index=extra.get("index")
            rows=evidence.get("observations",[])
            if type(index) is not int or not 0<=index<len(rows) or rows[index]["at"]!=extra.get("at"):
                raise ValueError("记录已变化，请重新打开")
            rows.pop(index)
            label="已移除这组记录"
    if market_lookup and active == "name" and (market_chat.REVIEW.search(text) or market_chat.PRICE.search(text)):
        pending = []
    trace = evidence.get("team_import", {})
    prior_basis = trace.get("cost_basis")
    requested_cost = team_cost.message_choice(text,prior_basis) if action=="message" else None
    if requested_cost:
        # Keep a standalone total selection out of purchase-price parsing.
        facts = re.sub(r"(?:按|用|选|采用|改用)(?:整件总额|整件成本|申报总额|总额|明细合计|分项合计|明细)\s*\d*(?:\.\d+)?(?:元)?(?:算)?", "", facts)
        if not facts.strip(" ，,。"):
            pending = []
    local_math = False
    if facts:
        parsed = _extract(facts, {"product": {}})
        for k in ("name", "brand", "style_code", "unit_cost", "other_variable_cost", "quantity"):
            if k in parsed:
                store.assign(product, k, parsed[k], "user_input", text)
        if 0 < parsed.get("reference_price", 0) <= 10000000:
            product["reference_price"] = parsed["reference_price"]
        for k in parsed.get("unknown_fields", []):
            store.assign(product, k, None, "user_input", text)
        store.local_changes(facts, product, pending)
        local_math = action == "message" and not business and not state.get("waiting_focus") and _local_arithmetic(text, product)
        if local_math:
            status = "本轮按商品成本在本机核算"
        if key and not local_math and not re.search(r"(?:不要|不用|不必|别|不准|不允许|先不)(?:再)?联网|离线|断网",text) and (not (choices or analyze) or any(ch.isdigit() for ch in facts)):
            try:
                activity.emit("在线模型正在理解店主的问题","识别商品、经营数据和需要核对的外部资料。")
                context = history
                if decision_requested and all(product.get(k) == state.get("product",{}).get(k) for k in ("name","brand","style_code")):
                    decision_poll = price_poll.Polls(DB_PATH).summary(sid,product)
                    aggregates = price_decision.inputs_for_ai(evidence, decision_poll)
                    if aggregates:
                        context = [*history, {"role":"assistant","text":"当前商品的分类证据汇总："
                                   + "\n".join(aggregates)[:1050]}]
                changes, focus, guidance, actual_model = gpt.request_tool(product, context, text, research_out=research)
                for change in changes:
                    if _grounded(change, facts) and change["field"] not in choices:
                        # Keep deterministic readings of explicit amounts in this turn, including fee sums.
                        field = change["field"]
                        if business and business["type"] == "volume_threshold" and field == "quantity" and not re.search(r"库存|现货|剩余|还剩|剩下",change["quote"]):
                            continue
                        if (field in slots.ALIASES and ledger[field]["status"]!="pending" and
                                not re.search(slots.ALIASES[field],change["quote"],re.I)):
                            continue
                        if (field in product and product.get("_quotes",{}).get(field)
                                and product["_quotes"][field] in text and product.get("_sources",{}).get(field)=="user_input"):
                            continue
                        store.assign(product, field, change["value"], "user_input_via_model", change["quote"])
                mode, status = "gpt", f"本轮模型 · {actual_model} · 金额由本机核算"
            except gpt.ProviderError as exc:
                model_failure = str(exc)
                status = f"本轮使用本地规则 · {exc}"

    if facts:
        named = shop_questions.ITEM_NAME.search(facts)
        if named:
            store.assign(product,"name",named[1].strip(),"user_input",named[0])
        elif not product.get("name"):
            named = re.search(r"(?:我这款|我这件|我的这款)([^，,。！？\s]{1,24}?)(?:每[件个只条双套盒瓶杯袋本台])?进价",facts)
            if named:
                store.assign(product,"name",named[1],"user_input",named[0])
    reference = state.get("market_reference")
    old_product = state.get("product", {})
    old_name = old_product.get("name") or ""
    parsed_name = product.get("name") or ""
    if (parsed_name and parsed_name != old_name and parsed_name in old_name and
            not re.search(r"换一|换成|改名|改为|商品名|品名|叫做|另一",text)):
        store.assign(product,"name",old_name,old_product.get("_sources",{}).get("name","user_input"),
                     old_product.get("_quotes",{}).get("name",old_name))
    changed = any(old_product.get(k) and product.get(k) != old_product[k] for k in ("name", "style_code", "brand"))
    if changed and facts:
        product.pop("barcode",None)
        product.pop("spec",None)
        product.pop("tag_price",None)
        evidence={}
        state.pop("field_evidence",None)
    if changed and facts:
        state.pop("market_context",None)
    if reference and changed:
        reference = None
        state.pop("market_reference", None)
    if facts:
        spec = shop_questions.ITEM_SPEC.search(facts)
        if spec:
            product["spec"] = spec[1].strip()
        normalized = store.normalize(facts)
        shop_questions.collect(product, normalized)
        if re.search(r"改成|改为|调到|调至|变成|变为|调整为|更正为", normalized):
            store.apply_corrections(product, normalized)
        if active and not choices:
            slots.reply_to_special(product,active,facts)
    scope_changed = False
    if action=="message":
        scope_changed = declared_cost.update(product,old_product,text)
    elif action in ("contract","capture") and (action=="contract" or extra.get("fields",{}).get("unit_cost") is not None):
        product.pop("declared_unit_total",None)
    slots.sync_facts(ledger, product)
    if "invalid_fee" in product and "invalid_fee" not in old_product:
        ledger["fee_rate_pct"].update(status="pending",value=None,reason="invalid")
    notices=slots.apply(ledger,product,choices)
    inputs=slots.effective(product,ledger)
    if inputs.get("fee_rate_pct") is not None and ledger["fee_rate_pct"]["status"] in ("defaulted","not_applicable"):
        inputs.pop("invalid_fee",None)
    basis = None
    if prior_basis and evidence.get("team_import") is trace:
        current = team_cost.inspect(prior_basis["stated"], product)
        basis = team_cost.choose(current, prior_basis, requested_cost, allow_defer=True)
        trace["cost_basis"] = basis
        inputs = team_cost.effective(inputs,basis)
    declared = product.get("declared_unit_total")
    cost_pending = declared and declared["scope"] != "before_fee" and not basis
    if cost_pending:
        inputs = {**inputs,"unit_cost":None}
        local_math = False
    inputs=field_evidence.candidates(inputs,evidence)
    if inputs.get("coupon") and inputs.get("reference_price") and not inputs.get("candidate_prices"):
        inputs={**inputs,"candidate_prices":[inputs["reference_price"]]}
    if action=="message" and inputs.get("unit_cost") is not None and inputs.get("candidate_prices"):
        activity.emit("本机核算候选价","进价 "+str(inputs["unit_cost"])+" 元，候选价 "+" / ".join(map(str,inputs["candidate_prices"]))+" 元。")
    market_plan = (market_chat.request(text,focus,inputs,state,market_enabled or bool(actual_model),research)
                   if not detail and market_lookup and action=="message" and not local_math and not revision else None)
    if market_plan and evidence.get("imported_retail",{}).get("quotes") and re.search(r"导入|已存|档案里",text) and not re.search(r"联网|再查|刷新|最新",text):
        market_plan = None
    if merchant_question and market_plan and not re.search(r"查价|比价|搜|查一下|查同款|查.{0,12}(?:报价|评价)|网上|淘宝|京东",text):
        market_plan = None
    block=shop_questions.blocking_question(inputs)
    exact=not block and all(inputs.get(k) is not None for k in slots.CORE[:4])
    force=bool(decision_requested or business or market_plan or revision) or state.get("analysis_requested",False) or action in ("capture","contract","shop_record","competition","observation","remove_observation","refresh_evidence")
    settlement = bool(inputs.get("coupon") and ("券" in text or re.search(r"承担|补给|出资|自己出", text)))
    unit_question = bool(inputs.get("candidate_prices") and inputs.get("unit_cost") is not None and
                         re.search(r"每(?:卖一|一)?件.{0,10}(?:剩|留|赚)|各剩多少|各留多少",text))
    if basis and (basis["choice"]=="defer" or requested_cost or re.search(r"抽成|费率|成本|重算|再算",text)):
        force = True
    if (settlement or unit_question or local_math) and not block:
        force = True
    style=dialogue_report.follow_up_style(text,focus)
    force=force or style in ("brief","experiment","explain","fee_limit")
    report=None
    if exact:
        report=store.report(inputs,extra)
        report["kind"]="calculated"
    elif not block or force or ledger[block[0]]["status"]!="pending" or ledger[block[0]]["asked_turn"] is not None:
        limitation=("涉及"+slots.LABELS[block[0]]+"的条件待核实，暂不计算依赖它的金额。") if block else ""
        report=dialogue_report.conditional(inputs,limitation)
    if report:
        dialogue_report.annotate(report,ledger)
        field_evidence.apply(report,evidence,inputs)
        if "team_import" in evidence:
            report["team_import"] = evidence["team_import"]
            if evidence["team_import"]["is_simulated"]:
                report["evidence_notice"] = "使用模拟商品资料，仅供演示。" + report.get("evidence_notice", "")

    if re.search(r"房租|租金|保本件数",facts): focus="rent"
    elif re.search(r"调价|降价|试穿",facts): focus="adjust"
    elif focus in (None,"price") and state.get("waiting_focus") and not re.search(r"换个问题|只比较|先不管",text):
        focus=state["waiting_focus"]
    focal_fields=[]
    if focus=="rent":
        focal_fields=["rent"]+([] if inputs.get("reference_price") else ["candidate_prices"])+list(slots.CORE[:3])
    elif focus=="adjust":
        focal_fields=["reference_price","tryons","purchases"]
    need_focus=[k for k in focal_fields if inputs.get(k) is None]
    specific=""
    if not block and not need_focus:
        specific=shop_questions.direct(inputs, report if exact else None, facts,focus)
    if hypothetical and report:
        specific = merchant_decisions.coupon_comparison(inputs, report, hypothetical[1]) or specific
    elif settlement and not block and report and not exact:
        settlement_text = merchant_decisions.coupon_amounts(inputs)
        if settlement_text:
            specific = settlement_text + "还要用这笔钱覆盖房租等固定开支。"
            report["business_answer"] = {"type":"coupon_settlement","title":"用券后每件剩多少","text":specific}
    if ((unit_question or local_math) and not settlement and not business and not block and inputs.get("fee_rate_pct") is not None
            and inputs.get("other_variable_cost") is not None and not specific and focus not in ("rent","adjust")):
        amounts = [(price, store.contribution(inputs,price)) for price in inputs["candidate_prices"]]
        specific = "，".join(f"{price:g} 元每件留下 {value:.2f} 元" for price,value in amounts)
        specific += "。已扣进价、逐件费用和抽成，房租等固定开支另算。"
    if market_plan and (focus=="market" or market_chat.PRICE.search(facts) and specific.startswith("打开")):
        specific=""
    if focus=="adjust" and specific and ("请分别报" in specific or specific.startswith("先确认")):
        specific="当前试穿与成交数据口径不一致，暂缓给出调价结论。"
    if focus in ("rent","adjust") and need_focus and not force:
        state["waiting_focus"]=focus
    else:
        state.pop("waiting_focus",None)
    reply=dialogue_report.summary(report,inputs,style) if report else ""
    if specific:
        reply=specific+("\n"+reply if inputs.get("usd_prices") and specific.startswith("按你给的结算汇率") else "")
    elif focus=="method" and style=="price" and re.search(r"怎么|如何|哪些|方法|步骤|技巧",facts) and not (choices or analyze):
        # The model classifies the topic. Only the state manager may phrase a question.
        if re.search(r"竞品|同款|比价|市场",facts):
            reply="选同款号或同规格的商品，记录标价、券后价和查询日期，再比较本店成本能否支撑这个价位。"
        elif re.search(r"调价|成交|客流|销量",facts):
            reply="在可比时段记录客流、试穿、成交和单件贡献，只改变一个价格条件，再比较总贡献。"
        else:
            reply="先逐档比较售价扣进货、包装运费和平台费后的单件贡献，再按经营目标缩小候选范围。"
    # Keep merchant-specific qualitative advice from the model. Amounts, stock
    # claims, and follow-up questions remain grounded in the local ledger.
    checked_guidance = guidance
    for measurement in re.findall(r"(?<![\d.])\d+(?:\.\d+)?\s*(?:英寸|厘米|毫米|毫升|千克)",product.get("spec") or ""):
        checked_guidance = checked_guidance.replace(measurement, "已知规格")
    if (actual_model and focus == "method" and guidance and not specific and not business
            and not settlement and not unit_question and not market_plan
            and not re.search(r"[0-9０-９￥¥$%？?]|[零一二两三四五六七八九十百千]+(?:元|块|折|成|件|单)|"
                              r"多少|几[件单元]|请(?:问|提供|告诉)|能否|是否|售价为|现价|销量为|必然|保证", checked_guidance)):
        reply = guidance.strip()[:350]
        force = True
    if force and report and report["assumptions"] and not notices:
        reply+="\n已采用的假设："+"；".join(report["assumptions"])+"。"
    if report and force and report.get("sensitivity") and not specific and choices and all(
            k in ("other_variable_cost","fee_rate_pct") and value[:2]==("unknown","unknown")
            for k,value in choices.items()):
        # The answer already explains the precise unconfirmed fees; keep their status on the report.
        notices=[]
    if notices:
        if report and report["kind"]=="conditional" and not force and not specific:
            reply=report["recommendation"]["basis"]
        reply=" ".join(notices)+("\n"+reply if reply else "")
    previous_rate = old_product.get("fee_rate_pct")
    if previous_rate is not None and inputs.get("fee_rate_pct") is not None and previous_rate != inputs["fee_rate_pct"] and re.search(r"更正|改成|改为|调至|调到",text):
        reply = f"已把抽成从 {previous_rate:g}% 改为 {inputs['fee_rate_pct']:g}%，本次已重算。\n" + reply
    wants_question=not force and (block or need_focus or not exact or choices)
    next_q=""
    state["active_field"]=None
    if not force and active and ledger[active]["status"]=="pending" and active not in choices and not block and not need_focus:
        # The owner's clarification or off-topic fact did not answer the visible question.
        # Keep its referent for the following turn without emitting the question again.
        state["active_field"]=active
        if re.search(r"(?:默认|缺省).*(?:多少|什么|吗|？)",text):
            reply=(f"{slots.LABELS[active]}的演示默认值是 {slots.DEFAULTS[active][1]}，尚未采用。"
                   if active in slots.DEFAULTS else f"{slots.LABELS[active]}没有预设值，可以跳过。")
    elif wants_question:
        if block:
            options=[block]
        else:
            candidates=list(dict.fromkeys(need_focus+list(slots.CORE)))
            options=[(k,slots.QUESTIONS[k]) for k in candidates]
        next_q=slots.ask(state,options,len(history)+(1 if text else 0))
    if next_q:
        if block and next_q.startswith(block[1]) and block[0]=="fee_rate_pct":
            reply="费用参数需要纠正。"
        reply=(reply+"\n" if reply else "")+next_q
    if not reply:
        reply="已保留当前资料，稍后补充具体数值即可更新报告。"
    if report and reference:
        reference_price = reference["price"]
        chosen = report["recommendation"]["price"]
        difference = round(chosen - reference_price, 2) if chosen is not None else None
        comparison = f"本会话选用的{reference['price_type']}为 {reference_price:g} 元"
        if difference is not None:
            comparison += ("，与建议价相同" if difference == 0 else
                           f"，建议试卖价比它{'高' if difference > 0 else '低'} {abs(difference):g} 元")
        reply += "\n" + comparison + "。请核对规格和优惠条件。"
    if business and report:
        if business["type"] == "observed_trial" and evidence.get("team_import", {}).get("is_simulated"):
            business = {**business, "simulated": True}
        response = (merchant_decisions.evaluate(business, inputs, block) if merchant_question
                    else sales_questions.evaluate(business, inputs, block))
        report["business_answer"] = response
        reply = response["text"]
        if response["type"] == "observed_trial":
            evidence = state.setdefault("field_evidence", {})
            evidence["chat_trial"] = {k:business[k] for k in ("rows","comparable","simulated","buyers_only","issue") if k in business}
            report["recommendation"].update(price=response.get("trial_price"), basis=response["text"].splitlines()[-1])
        if not actual_model:
            status = "本轮由本机核算 · " + ("情景假设" if response.get("simulated") else "店主提供的信息")
    market_result = None
    price_and_market = False
    if market_plan:
        if market_plan["query"]:
            activity.emit("本轮查询",market_plan["query"]+" · "+"、".join(site_research.FACETS[k] for k in market_plan["kinds"]))
        web_available=bool(actual_model and research and not market_plan.get("exact_code"))
        market_result = market_chat.answer(market_plan, market_lookup, inputs, public_fallback=web_available)
        for item in market_result["items"]:
            activity.emit("采用的海纳参考资料",item["title"]+" · "+item["detail"],item.get("url",""))
        if web_available and market_plan["query"]:
            site_research.enrich(market_result,market_plan,text,reply if report else "",credentials)
        if market_plan["query"]:
            if knowledge:
                n=knowledge.save(market_plan["query"],market_result)
                if n: activity.emit("已记入商品知识库",f"{n} 条来源记录，可按商品查询。")
            old_market = state.get("market_context") or {}
            previous = (old_market.get("result",{}).get("items",[]) if old_market.get("query")==market_plan["query"] else [])
            kept = [item for item in previous if item["kind"] not in market_plan["kinds"]]
            state["market_context"] = {**market_plan, "result": {**market_result,"items":kept+market_result["items"]}}
            state.pop("market_waiting", None)
        else:
            state["market_waiting"] = {"kinds": market_plan["kinds"]}
        asks_own_price = re.search(r"我(?:该|应该)?卖多少|建议(?:卖|定价|定)多少|该定多少|怎么定价|我(?:该|应该)?怎么卖",text)
        has_price = report and (report["recommendation"]["price"] is not None or inputs.get("candidate_prices"))
        price_and_market = bool(report and (business or settlement or unit_question or asks_own_price or
                                (market_plan["deciding"] or market_chat.PRICING.search(text)) and has_price))
        if asks_own_price and report and not (has_price or business or settlement or block):
            if inputs.get("unit_cost") is None:
                reply = "先核对每件进货价，才能判断参考报价会不会让你亏钱。这件货进价多少？"
            elif inputs.get("other_variable_cost") is None:
                reply = "已记下进价。每件另付多少包装和运费？算进去后才能给你试卖价。"
            elif inputs.get("fee_rate_pct") is None:
                reply = "进货和逐件费用已经有了。你的销售渠道抽成多少？线下无抽成可以填 0。"
            else:
                reply = "卖一件，你至少希望留下多少钱付房租和人工？按这个目标就能算出试卖起价。"
        reply = ((reply + "\n") if price_and_market else "") + market_result["text"]
    retail = retail_evidence.summarize(evidence)
    if retail["quotes"] or retail["sales"]:
        if report:
            report["retail_summary"] = {"reference":retail["reference"],"verified":retail["verified"],"receipts":retail["receipts"]}
        if action=="message" and not business and re.search(r"对账|实收(是多少|多少|了多少)|导入的实收",text):
            reply=retail_evidence.describe(retail)
            if report:
                report["business_answer"]=dict(type="receipts",title="已核对的门店记录",text=reply)
        elif action in ("contract","shop_record") or (action=="message" and re.search(r"同款|行情|报价|对账|实收|定价|怎么卖|卖多少",text)):
            reply += "\n" + retail_evidence.describe(retail)
        if action=="message" and retail["quotes"] and re.search(r"报价|比价|同款|参考价|会员价",text):
            details=retail_evidence.describe(retail)+"\n"+retail_evidence.quote_details(retail["quotes"])
            reply=(reply+"\n" if business or market_plan else "")+details
            if report:
                report["quote_sources"]=[{"title":q["source"],"url":q["url"]} for q in retail["quotes"][:4] if q.get("url")]
    if action=="competition" or (action=="message" and re.search(r"竞争情景|竞争试算",text)):
        params=evidence.get("competition_assumptions")
        if params:
            answer=shop_competition.evaluate(inputs,params)
        else:
            answer=dict(type="competition",title="竞争情景",text="请在更多工具打开「比较竞争情景」，填写对手价和客群假设后可比较两档售价。")
        reply=answer["text"]
        if report:
            report["business_answer"]=answer
            report["recommendation"].update(price=None,basis="情景估算仍需用真实试卖复核。")
    if action=="message" and re.search(r"调查结果|询价结果|问卷|支付意愿|愿买比例|哪档更愿意买",text):
        poll=price_poll.Polls(DB_PATH).summary(sid,product)
        reply=(reply+"\n" if business else "")+price_poll.report_text(poll)
        if report:
            report["poll"]=poll
            if not business:
                report["business_answer"]=dict(type="poll",title="顾客询价",text=reply)
                report["recommendation"].update(price=None,basis="口头意愿仍需实付试卖验证。")
    if report and state.get("market_context"):
        report["market_lookup"] = state["market_context"]["result"]
    if basis and report:
        report["cost_basis"] = basis
        note = team_cost.describe(basis,inputs,amounts=not block)
        if basis["choice"]=="defer":
            report["recommendation"].update(price=None,basis=note)
            report["simulation"].update(price_floor=None,candidate_results=[])
            report["sensitivity"]=[]
            if action in ("contract","analyze","competition") or requested_cost or business or unit_question or re.search(r"定价|卖|贡献|多少钱|再算|成本|抽成|费率",text):
                report["business_answer"]=dict(type="cost_basis",title="成本待核",text=note)
                reply=note+("\n"+retail_evidence.quote_details(retail["quotes"]) if retail["quotes"] and re.search(r"报价|同款|比价",text) else "")
        elif action=="contract" or requested_cost or (not business and not market_plan and not re.search(r"报价|问卷|行情",text) and re.search(r"费率|抽成|再算|重算",text)):
            reply=note if not block and not business else note+"\n"+reply
    if revision:
        frame = dict(inputs)
        title = "成本变更试算" if revision["trial"] else "成本更正"
        if revision.get("issue"):
            reply = revision["issue"]
        elif basis and basis["choice"] != "itemized":
            reply = "当前商品按导入的整件总额或待核成本处理，请先核对成本明细再比较。"
        else:
            frame[revision["field"]] = revision["amount"]
            label = slots.LABELS[revision["field"]]
            reply = (f"按{label} {revision['amount']:g} 元试算，商品档案保留原值。" if revision["trial"]
                     else f"已把{label}更新为 {revision['amount']:g} 元。")
            needed = [slots.LABELS[k] for k in ("unit_cost","other_variable_cost","fee_rate_pct","candidate_prices")
                      if frame.get(k) is None]
            if block:
                reply += block[1]
            elif needed:
                reply += dialogue_report.conditional_advice(dialogue_report.conditional(frame), frame, "price")
            else:
                reply += "、".join(f"卖 {price:g} 元每件留下 {store.contribution(frame,price):.2f} 元"
                                   for price in frame["candidate_prices"]) + "，房租等固定开支另算。"
        if report:
            report["business_answer"] = dict(type="cost_preview" if revision["trial"] else "cost_revision",
                                             title=title, text=reply)
    if declared and not basis:
        if declared["scope"] != "before_fee":
            note = declared_cost.prompt(product)
            code_lookup = bool(market_result and market_plan.get("exact_code"))
            if code_lookup:
                reply = market_result["text"] + "\n" + note
            if report:
                report["recommendation"].update(price=None,basis=note)
                report["simulation"].update(price_floor=None,candidate_results=[])
                report["sensitivity"]=[]
                cost_question = scope_changed or action=="analyze" or (action=="message" and
                    (unit_question or revision or re.search(r"成本|费用|卖|剩|赚|保本|试算|定价|抽成|售价|多少钱",text)))
                if code_lookup:
                    report["business_answer"]={"type":"cost_basis","title":"同款报价与成本","text":reply}
                if cost_question and not market_result and focus!="method" and not (
                        report.get("business_answer",{}).get("type") in ("fit_feedback","stock_intent","poll","receipts")):
                    report["business_answer"]={"type":"cost_basis","title":"核对每件总成本","text":note}
                    reply=note
                    if next_q and state.get("active_field"):
                        ledger[state["active_field"]]["asked_turn"] = None
                    state["active_field"]=None
            elif scope_changed and not code_lookup:
                reply=note
        elif scope_changed and not (inputs.get("candidate_prices") or market_result or business):
            reply=f"已按每件 {declared['amount']:.2f} 元记录进货、包装和运费合计，后续只另扣未包含的费用。你想比较哪两个售价？"
        if report and declared["scope"]=="before_fee":
            report["formula"] = "单件贡献 = 商家结算收入 − 平台费用 − 抽成前整件成本 − 另付逐件费用。固定成本另列。"
            for k,label_name in (("unit_cost","抽成前整件成本"),("other_variable_cost","另付逐件费用")):
                if k in report.get("parameters",{}):
                    report["parameters"][k]["label"]=label_name
    if detail and not business:
        reply = detail
        if next_q and state.get("active_field"):
            ledger[state["active_field"]]["asked_turn"] = None
        state["active_field"] = None
        if report:
            report["business_answer"] = {"type":"product_detail","title":"商品资料","text":reply}
    if (decision_requested and report and not (detail or business or settlement or revision or block or cost_pending)
            and not (basis and basis["choice"]=="defer")):
        decision_poll = price_poll.Polls(DB_PATH).summary(sid,product)
        decision_inputs = {**inputs, "candidate_prices": product.get("candidate_prices") or []}
        quantity_quote = product.get("_quotes", {}).get("quantity", "")
        if (product.get("_sources", {}).get("quantity", "").startswith("user_input")
                and re.search(r"进货|进了|采购", quantity_quote) and not re.search(r"库存|现货|盘点|剩余|还剩", quantity_quote)):
            decision_inputs.pop("quantity", None)
        decision = price_decision.compare(decision_inputs, evidence, decision_poll)
        if decision:
            if reference and decision["trial_price"] is not None:
                delta = round(decision["trial_price"] - reference["price"], 2)
                comparison = "相同" if not delta else f"{'高' if delta>0 else '低'} {abs(delta):g} 元"
                decision["text"] += f" 与选用的 {reference['price']:g} 元报价相比，建议价{comparison}。"
            report["business_answer"] = decision
            reply = decision["text"]
            if decision_followup:
                examples = decision["calculation"].splitlines()[:3]
                reply = reply + "\n" + "\n".join(examples)
            report["recommendation"].update(price=decision["trial_price"], basis=reply)
            if next_q and state.get("active_field"):
                ledger[state["active_field"]]["asked_turn"] = None
            next_q, state["active_field"] = None, None
    if model_failure and not actual_model:
        reply += "\n（本轮由本机回答，联网模型未返回可用答复。）"
    if label:
        history.append({"role":"user","text":label,"at":_now()})
    if text:
        history.append({"role":"user", "text":text, "at":_now()})
    history.append({"role":"assistant","text":reply,"at":_now(),"mode":mode,
                    "model":actual_model if mode=="gpt" else None, "question_field":state["active_field"] if next_q else None})
    history[-1]["reply_badge"] = ((("DeepSeek" if actual_model.lower().startswith("deepseek") else "GPT") +
                                   (" 已回答" if guidance and guidance in reply else " 参与分析")) if actual_model else "联网未完成" if model_failure
                                    else "本机核算" if report else "本机处理")
    history[-1]["model_status"] = status
    if activity.current() and activity.current().events:
        history[-1]["activity"]=list(activity.current().events)
    if market_result:
        history[-1]["market"] = {"items":market_result["items"],"needs_key":market_result.get("needs_key",False),
                                 "query":market_plan["query"],"kinds":market_plan["kinds"],"optional_key":market_result.get("optional_key",False),
                                 "citations":market_result.get("citations",[]),"text":market_result["text"]}
        if price_and_market and market_result["text"]:
            compact = reply.replace(market_result["text"], "", 1).strip()
            if compact:
                if not market_result["items"] and not market_result.get("citations") and market_plan["query"]:
                    compact += "\n本次未取得可核对的市场资料，以上按店内数据测算。"
                history[-1]["summary"] = compact
    calculation = (report or {}).get("business_answer",{}).get("calculation")
    if calculation:
        history[-1]["calculation"] = calculation
    state.update(product=product, pending=[state["active_field"]] if state["active_field"] else [], last_report=report,
                 status="analysis_ready" if report else "intake")
    save_session(sid, state)
    return {"session_id":sid,"reply":reply,"state":state,"ready":bool(report),
            "report":report,"mode":mode,"model_status":status}


def handle_message(session_id: str | None, message: str, action: str="message", extra: dict | None=None, *, market_lookup=None, market_enabled=False, knowledge=None) -> dict:
    if action not in ("message", "analyze", "reset", "resume", "feedback","capture","contract","shop_record","competition","observation","remove_observation","portfolio"):
        raise ValueError("未知的会话操作")
    if not isinstance(message, str) or len(message)>6000 or (action=="message" and not message.strip()):
        raise ValueError("请输入 1 至 6000 个字符")
    if session_id is not None and (not isinstance(session_id,str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}",session_id)):
        raise ValueError("会话编号无效")
    if extra is not None and not isinstance(extra,dict):
        raise ValueError("附加参数必须是对象")
    sid = str(uuid.uuid4()) if not session_id or action=="reset" else session_id
    with _SESSION_LOCKS[hash(sid) % len(_SESSION_LOCKS)]:
        if action == "message":
            from backend.shared_service import chat_time_budget
            with chat_time_budget(45 if (extra or {}).get("online_wait") is True else None):
                return _turn(sid, message.strip(), action, extra or {}, market_lookup, market_enabled, knowledge)
        return _turn(sid, message.strip(), action, extra or {}, market_lookup, market_enabled, knowledge)
