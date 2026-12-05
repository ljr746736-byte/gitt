"""Private loopback service shared by the Windows and Android application windows."""
import hmac
import json
import re
import secrets
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from backend import agent_orchestrator as agent
from backend import gpt_dialogue

MODEL = "gpt-4o-mini"
_active = None
_lifecycle = threading.Lock()


class Device:
    def __init__(self, data_dir, html):
        self.directory = Path(data_dir)
        self.directory.mkdir(parents=True, exist_ok=True)
        agent.DB_PATH = self.directory / "agent_sessions.sqlite3"
        self.database = agent.DB_PATH
        self.lock = threading.Lock()
        self.key = ""
        self.model = MODEL
        self.secret = secrets.token_urlsafe(32)
        self.page = html
        with sqlite3.connect(self.database) as db:
            db.execute("CREATE TABLE IF NOT EXISTS last_opened (slot INTEGER PRIMARY KEY, session_id TEXT)")
        self.original_settings = gpt_dialogue.settings
        gpt_dialogue.settings = self.settings

    def settings(self):
        return self.key, self.model, "https://api.openai.com/v1"

    def handle(self, path, payload):
        with self.lock:
            if path == "/api/model":
                key, model = payload.get("key"), payload.get("model", MODEL)
                if not isinstance(key,str) or len(key)>1024 or not key.isascii() and key:
                    raise ValueError("请输入有效的 API Key")
                if key and (not key.isprintable() or any(ch.isspace() for ch in key)):
                    raise ValueError("密钥中包含空格或换行")
                if not isinstance(model,str) or not re.fullmatch(r"[a-zA-Z0-9._:/-]{1,120}",model):
                    raise ValueError("请检查模型名称")
                self.key, self.model = key, model
                return {"configured":bool(key), "model":model}
            if path != "/api/agent/message":
                raise KeyError(path)
            action = payload.get("action","message")
            sid = payload.get("session_id")
            if action=="resume" and not sid:
                with sqlite3.connect(self.database) as db:
                    row=db.execute("SELECT session_id FROM last_opened WHERE slot=1").fetchone()
                sid=row[0] if row else None
            result=agent.handle_message(sid,payload.get("message",""),action)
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
        script = '<script nonce="'+nonce+'">window.pricePilotSession='+json.dumps(device.secret)+';</script>'
        page = device.page.replace("<script>",'<script nonce="'+nonce+'">').replace("</head>",script+"</head>",1)
        policy = f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'unsafe-inline'; connect-src 'self'; img-src data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
        self.reply(200,page,"text/html; charset=utf-8",policy)

    def do_POST(self):
        origin=self.headers.get("Origin")
        token=self.headers.get("Authorization","")
        if (self.headers.get("Host")!=self.server.authority or (origin and origin!="http://"+self.server.authority)
                or not hmac.compare_digest(token,"Bearer "+self.server.device.secret)):
            return self.reply(403,{"error":"请从定价AI应用中操作"})
        try:
            size=int(self.headers.get("Content-Length",0))
            if self.headers.get_content_type()!="application/json" or not 0<size<=65536:
                raise ValueError("消息格式或长度无效")
            payload=json.loads(self.rfile.read(size))
            if not isinstance(payload,dict):
                raise ValueError("请求格式无效")
            self.reply(200,self.server.device.handle(urlsplit(self.path).path,payload))
        except KeyError:
            self.reply(404,{"error":"未知功能"})
        except (TypeError,ValueError) as exc:
            self.reply(400,{"error":str(exc)})
        except Exception:
            self.reply(500,{"error":"本机处理失败，请重新打开应用。"})


def start(data_dir, page):
    global _active
    with _lifecycle:
        if not _active:
            server=ThreadingHTTPServer(("127.0.0.1",0),LocalHandler)
            try:
                server.device=Device(data_dir,page)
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
                _active.device.key=""
                gpt_dialogue.settings=_active.device.original_settings
            _active=None
