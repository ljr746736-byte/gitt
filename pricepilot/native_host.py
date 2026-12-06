"""Private loopback service shared by the Windows and Android application windows."""
from datetime import datetime, timezone
import hmac
import json
import os
import time
import re
import secrets
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from backend import agent_orchestrator as agent
from backend import gpt_dialogue, haina, shared_service, research_activity as activity
from backend.market_knowledge import Knowledge
from backend import shop_portfolio, capture_scan, label_lookup, team_contract, team_cost, decisions, photo_proof
from backend.price_poll import Polls
from backend.guest_survey import GuestSurvey
from backend.app_trials import AppTrials
from backend.price_history import PriceHistory

MODEL = gpt_dialogue.MODEL
_active = None
_lifecycle = threading.Lock()


class Device:
    def __init__(self, data_dir, html, updates=None):
        self.updates = updates
        self.directory = Path(data_dir)
        self.directory.mkdir(parents=True, exist_ok=True)
        agent.DB_PATH = self.directory / "agent_sessions.sqlite3"
        self.database = agent.DB_PATH
        self.price_history = PriceHistory(self.database)
        self.polls = Polls(self.database)
        self.guest = GuestSurvey(self.polls)
        self.knowledge = Knowledge(self.database)
        self.app_trials = AppTrials(self.database)
        self.market_key = shared_service.Service.configured(self.database)
        self.market_lock = threading.Lock()
        self.last_lookup = {}
        self.lock = threading.Lock()
        self.key = self.market_key
        self.model = MODEL
        self.secret = secrets.token_urlsafe(32)
        self.page = html
        with sqlite3.connect(self.database) as db:
            db.execute("CREATE TABLE IF NOT EXISTS last_opened (slot INTEGER PRIMARY KEY, session_id TEXT)")
        self.original_settings = gpt_dialogue.settings
        gpt_dialogue.settings = self.settings

    def settings(self):
        return self.key, self.model, "https://api.openai.com/v1"

    def market_request(self, path, payload):
        if path == "/api/market/status":
            return {"configured": bool(self.market_key)}
        query = payload.get("query", "")
        if not isinstance(query, str) or len(query) > 160:
            raise ValueError("请输入 160 字以内的商品名称或款号")
        query = query.strip()
        if path == "/api/market/history":
            return {"snapshots": self.price_history.recent(haina.PROVIDER, query or None, kinds=("product","basic","deal"))}
        if path != "/api/market/search":
            raise KeyError(path)
        if not query:
            raise ValueError("请先输入商品名称或款号")
        kind = payload.get("kind", "product")
        if not isinstance(kind, str) or kind not in haina.PATHS:
            raise ValueError("请选择有效的海纳接口")
        with self.market_lock:
            now = time.monotonic()
            if now - self.last_lookup.get(kind, 0.0) < 0.21:
                raise ValueError("查询过于频繁，请稍后再试")
            self.last_lookup[kind] = now
            key = self.market_key
        offers = haina.lookup(key, query, kind)
        snapshot=self.price_history.save(haina.PROVIDER, query, offers, kind)
        self.knowledge.remember_snapshot(snapshot)
        return {"snapshot":snapshot}

    def chat_lookup(self, query, kind, refresh):
        old = next(iter(self.price_history.recent(haina.PROVIDER, query, limit=1, kinds=(kind,))), None)
        if old and not refresh:
            age = datetime.now(timezone.utc) - datetime.fromisoformat(old["checked_at"])
            if 0 <= age.total_seconds() < 900:
                activity.emit("采用海纳的近期查询记录",query+" · "+kind)
                return {"snapshot": old, "cached": True}
        if not self.market_key:
            activity.emit("共享比价服务暂未启用",{"product":"商品报价","review":"商品评价","basic":"商品基础资料","deal":"优惠信息"}[kind])
            return {"error": "共享比价服务暂未启用。", "missing_key": True, "snapshot": old, "cached": True}
        try:
            with self.market_lock:
                now = time.monotonic()
                if now - self.last_lookup.get(kind, 0.0) < 0.21:
                    raise ValueError("请求较密，请稍后再查。")
                self.last_lookup[kind] = now
                key = self.market_key
            label={"product":"商品报价","basic":"商品资料","review":"商品评价","deal":"券后优惠"}[kind]
            activity.emit("正在查询海纳"+label,query+" · gw-openapi.zhidemai.com")
            offers = haina.lookup(key, query, kind, timeout=7)
            activity.emit("海纳返回"+label,f"{len(offers)} 条，正在核对与商品的匹配程度。")
            return {"snapshot": self.price_history.save(haina.PROVIDER, query, offers, kind)}
        except (haina.HainaError, ValueError) as exc:
            activity.emit("海纳查询未完成",str(exc))
            return {"error": str(exc), "snapshot": old, "cached": True}

    def handle(self, path, payload):
        if path == "/api/market/check":
            if not self.market_key:
                return {"ok": False, "detail": "此版本未启用团队比价服务。"}
            try:
                with shared_service.chat_time_budget(45):
                    rows = haina.lookup(self.market_key, "保温杯", "product", timeout=40)
                priced = [r for r in rows if r.get("title") and r.get("price") and r.get("url")]
                if not priced:
                    return {"ok": False, "detail": "海纳响应中没有可核对的商品报价。"}
                return {"ok": True, "detail": f"收到 {len(priced)} 条带来源的保温杯报价。"}
            except (haina.HainaError, ValueError) as error:
                return {"ok": False, "detail": str(error)}
        if path == "/api/model/check":
            if not self.key:
                return {"ok": False, "detail": "此版本未启用团队 AI 服务。请检查应用内更新。"}
            try:
                with shared_service.chat_time_budget(45):
                    _, _, _, model = gpt_dialogue.request_tool({}, [], "一家新店想试卖一个水杯，第一天应记录什么？", self.settings())
                if not model:
                    raise gpt_dialogue.ProviderError("团队服务没有返回模型名称。")
                return {"ok": True, "provider": "DeepSeek" if model.lower().startswith("deepseek") else "GPT", "detail": f"模型已实际应答 · {model}"}
            except gpt_dialogue.ProviderError as error:
                return {"ok": False, "detail": str(error)}
        if path == "/api/portfolio/import":
            return shop_portfolio.import_product(payload)
        if path == "/api/knowledge/search":
            query=payload.get("query","")
            if not isinstance(query,str) or len(query)>160: raise ValueError("请输入商品名或款号")
            return {"entries":self.knowledge.find(query)}
        if path == "/api/team/preview":
            return team_contract.preview(payload.get("payload"), payload.get("index", 0))
        if path == "/api/app-trials/record":
            return self.app_trials.record(payload)
        if path == "/api/app-trials/summary":
            return self.app_trials.summary()
        if path == "/api/intake/voice":
            return {"draft":capture_scan.voice_draft(payload.get("text"))}
        if path == "/api/intake/catalog":
            return label_lookup.catalog(payload.get("barcode"))
        if path == "/api/intake/lookup":
            return label_lookup.lookup(payload.get("fields"), self.chat_lookup, self.settings())
        if path == "/api/intake/scan":
            return capture_scan.scan(payload,self.settings())
        if path.startswith("/api/update/") and self.updates is not None:
            return self.updates.handle(path.removeprefix("/api/update/"), payload)
        if path.startswith("/api/market/") and path != "/api/market/reference":
            return self.market_request(path, payload)
        with self.lock:
            if path.startswith("/api/poll/") or path in ("/api/intake/proof","/api/team/export"):
                sid=payload.get("session_id")
                if not isinstance(sid,str) or not re.fullmatch("[a-zA-Z0-9_-]{1,100}",sid):
                    raise ValueError("请先打开商品会话")
                product=agent.load_session(sid).get("product",{})
                if path=="/api/team/export":
                    with sqlite3.connect(self.database) as db:
                        if not db.execute("SELECT name FROM sqlite_master WHERE name='team_originals'").fetchone():
                            raise ValueError("请先导入并确认商品成本")
                        row = db.execute("SELECT payload FROM team_originals WHERE session_id=?",(sid,)).fetchone()
                    return team_cost.handoff(json.loads(row[0]) if row else None, agent.load_session(sid))
                if path=="/api/intake/proof":
                    with sqlite3.connect(self.database) as db:
                        return {"image":photo_proof.read(db,sid,payload.get("id"))}
                if path=="/api/poll/create":
                    self.polls.create(sid,product,payload.get("prices"))
                current=self.polls.summary(sid,product)
                if path in ("/api/poll/current","/api/poll/create"):
                    return {"poll":current}
                if not current or not current["open"] or payload.get("id")!=current["id"]:
                    raise ValueError("调查已结束或已切换商品")
                key=current["id"]
                if path=="/api/poll/end":
                    self.polls.end(sid,key)
                    if self.guest.key==key:
                        self.guest.stop()
                elif path=="/api/poll/share":
                    return {"url":self.guest.start(key)}
                elif path=="/api/poll/next":
                    ticket=payload.get("ticket","")
                    if not isinstance(ticket,str) or not re.fullmatch("[a-zA-Z0-9-]{36}",ticket):
                        raise ValueError("本次答题编号无效")
                    return self.polls.ballot(key,ticket)
                elif path=="/api/poll/vote":
                    self.polls.vote(key,payload.get("ticket"),payload.get("yes"))
                else:
                    raise KeyError(path)
                return {"poll":self.polls.summary(sid,product)}
            if path == "/api/market/reference":
                sid = payload.get("session_id")
                ref = None
                if payload.get("clear") is not True:
                    snapshot_id, index = payload.get("snapshot_id"), payload.get("index")
                    if type(snapshot_id) is not int or type(index) is not int:
                        raise ValueError("请选择知识库中已有的报价")
                    ref = self.price_history.reference(snapshot_id, index)
                return agent.set_market_reference(sid, ref,payload.get("match"))
            if path == "/api/agent/decision":
                sid=payload.get("session_id")
                if not isinstance(sid,str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}",sid):
                    raise ValueError("请先打开定价会话")
                state=agent.load_session(sid)
                result=decisions.record(state,payload)
                agent.save_session(sid,state)
                return {"decision":decisions.public(result)}
            if path != "/api/agent/message":
                raise KeyError(path)
            action = payload.get("action","message")
            sid = payload.get("session_id")
            if action=="resume" and not sid:
                with sqlite3.connect(self.database) as db:
                    row=db.execute("SELECT session_id FROM last_opened WHERE slot=1").fetchone()
                sid=row[0] if row else None
            result=agent.handle_message(sid,payload.get("message",""),action,payload.get("extra"), market_lookup=self.chat_lookup, market_enabled=bool(self.market_key),knowledge=self.knowledge)
            result["report_id"]=decisions.report_id(result.get("report"))
            result["decision"]=decisions.public(decisions.latest(result["state"],result["report_id"]))
            result["state"].pop("decisions",None)
            with sqlite3.connect(self.database) as db:
                db.execute("INSERT OR REPLACE INTO last_opened VALUES(1,?)",(result["session_id"],))
            return result


class LocalHandler(BaseHTTPRequestHandler):
    def log_message(self,*_):
        pass

    def reply(self, status, body, mime="application/json; charset=utf-8", policy=None):
        raw = body.encode("utf-8") if isinstance(body,str) else json.dumps(body,ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type",mime)
        self.send_header("Content-Length",str(len(raw)))
        self.send_header("Cache-Control","no-store")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("X-Frame-Options","DENY")
        if policy:
            self.send_header("Content-Security-Policy",policy)
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        device = self.server.device
        path = urlsplit(self.path).path
        if self.headers.get("Host") != self.server.authority or not hmac.compare_digest(path,"/open/"+device.secret):
            return self.reply(404,{"error":"请从定价AI打开"})
        nonce = secrets.token_urlsafe(18)
        script = '<script nonce="'+nonce+'">window.pricePilotSession='+json.dumps(device.secret)+';window.pricePilotUpdates='+json.dumps(device.updates is not None)+';</script>'
        page = device.page.replace("<script>",'<script nonce="'+nonce+'">').replace("</head>",script+"</head>",1)
        policy = f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'unsafe-inline'; connect-src 'self'; img-src data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
        self.reply(200,page,"text/html; charset=utf-8",policy)

    def stream_message(self,path,payload):
        self.send_response(200)
        self.send_header("Content-Type","application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.end_headers()
        def send(value):
            try:
                self.wfile.write((json.dumps(value,ensure_ascii=False)+"\n").encode())
                self.wfile.flush()
            except (BrokenPipeError,ConnectionResetError):
                pass
        with activity.observe(send):
            try:
                result=self.server.device.handle(path,payload)
                send({"type":"result","data":result})
            except (ValueError,haina.HainaError,gpt_dialogue.ProviderError) as exc:
                send({"type":"error","error":str(exc)})
            except Exception:
                send({"type":"error","error":"本轮处理未完成，可以重试。"})
    def do_POST(self):
        origin=self.headers.get("Origin")
        token=self.headers.get("Authorization","")
        if (self.headers.get("Host")!=self.server.authority or (origin and origin!="http://"+self.server.authority)
                or not hmac.compare_digest(token,"Bearer "+self.server.device.secret)):
            return self.reply(403,{"error":"请从定价AI应用中操作"})
        try:
            size=int(self.headers.get("Content-Length",0))
            if self.headers.get_content_type()!="application/json" or not 0<size<=(6400000 if urlsplit(self.path).path in ("/api/intake/scan","/api/agent/message") else 520000 if urlsplit(self.path).path in ("/api/team/preview","/api/portfolio/import") else 65536):
                raise ValueError("消息格式或长度无效")
            payload=json.loads(self.rfile.read(size))
            if not isinstance(payload,dict):
                raise ValueError("请求格式无效")
            path=urlsplit(self.path).path
            if size>65536 and path=="/api/agent/message" and payload.get("action") not in ("contract","capture"):
                raise ValueError("消息过长")
            if path=="/api/agent/message" and payload.get("action","message")=="message" and self.headers.get("Accept")=="application/x-ndjson":
                return self.stream_message(path,payload)
            self.reply(200,self.server.device.handle(path,payload))
        except (haina.HainaError, gpt_dialogue.ProviderError) as exc:
            self.reply(502,{"error":str(exc)})
        except KeyError:
            self.reply(404,{"error":"未知功能"})
        except (TypeError,ValueError) as exc:
            self.reply(400,{"error":str(exc)})
        except Exception:
            self.reply(500,{"error":"本机处理失败，请重新打开应用。"})


def start(data_dir, page, updates=None):
    global _active
    with _lifecycle:
        if not _active:
            server=ThreadingHTTPServer(("127.0.0.1",0),LocalHandler)
            try:
                server.device=Device(data_dir,page,updates)
                server.authority=f"127.0.0.1:{server.server_port}"
                threading.Thread(target=server.serve_forever,daemon=True).start()
                _active=server
            except Exception:
                server.server_close()
                raise
        return "http://"+_active.authority+"/open/"+_active.device.secret


def stop():
    global _active
    with _lifecycle:
        if _active:
            _active.shutdown()
            _active.server_close()
            with _active.device.lock:
                _active.device.guest.stop()
                _active.device.key=""
                _active.device.market_key=""
                gpt_dialogue.settings=_active.device.original_settings
            _active=None
