"""PricePilot operator service. Bind behind a TLS reverse proxy on the same host."""
import contextlib
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend import capture_scan, label_lookup, gpt_dialogue as gpt, haina, research_activity as activity, site_research


def text(value, limit):
    if not isinstance(value,str) or not 0 < len(value) <= limit:
        raise ValueError("invalid text")
    return value


def array(value, limit):
    if not isinstance(value,list) or len(value)>limit:
        raise ValueError("invalid list")
    return value


def secret(name):
    directory = os.getenv("CREDENTIALS_DIRECTORY")
    if directory:
        return (Path(directory) / name).read_text().strip()
    return os.getenv(name, "")


class Operations:
    def __init__(self):
        self.model = os.environ.get("OPENAI_MODEL") or gpt.MODEL
        self.gpt_key = secret("OPENAI_API_KEY")
        self.market_key = secret("SMZDM_API_KEY")

    def run(self, name, data):
        if name == "market":
            return haina.lookup(self.market_key, text(data["query"],160), data["kind"])
        credentials = (self.gpt_key,self.model,"https://api.openai.com/v1")
        if name == "label_search":
            return label_lookup.web_lookup(text(data["query"],160), credentials)
        if name == "scan":
            return capture_scan.scan({"mode":"cloud","image":data["image"],"source":data["source"]},credentials)
        if name == "dialogue":
            if not isinstance(data["product"],dict):
                raise ValueError("invalid product")
            product = {k:v for k,v in data["product"].items() if k in gpt.FIELDS}
            history = []
            for item in array(data["history"],8):
                if not isinstance(item,dict) or item["role"] not in ("user","assistant"):
                    raise ValueError("invalid history")
                history.append({"role":item["role"],"text":text(item["text"],1200),"feedback":"missed" if item.get("feedback")=="missed" else ""})
            research = {}
            changes, focus, guidance, model = gpt.request_tool(product,history,text(data["message"],2000),credentials,research_out=research)
            return dict(changes=changes,focus=focus,guidance=guidance,model=model,research=research)
        if name == "search":
            kinds = array(data["kinds"],5)
            if any(k not in site_research.FACETS for k in kinds): raise ValueError("invalid search kind")
            return site_research.search(text(data["query"],160),kinds,[text(s,80) for s in array(data["aspects"],20)],credentials)
        if name == "advice":
            records = array(data["records"],15)
            for r in records:
                text(r["text"],1000)
                array(r["sources"],6)
            return site_research.interpret(text(data["question"],800),records,str(data["reply"])[:1500],credentials)
        raise KeyError(name)


class Limits:
    def __init__(self, database, daily):
        self.db, self.daily = database, daily
        with sqlite3.connect(database) as db:
            db.execute("CREATE TABLE IF NOT EXISTS quota (bucket TEXT, period INTEGER, used INTEGER, PRIMARY KEY (bucket,period))")

    def reserve(self, address, device):
        now=int(time.time())
        day=now//86400
        # Count overall first. A fresh installation or a changed IP cannot reset this budget.
        rows=[("day:all", day, self.daily),("ip:"+address, now//60, 12),("device:"+device, day, 80)]
        with sqlite3.connect(self.db,timeout=3) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM quota WHERE (bucket LIKE 'ip:%' AND period < ?) OR (bucket NOT LIKE 'ip:%' AND period < ?)",(now//60-1,day-1))
            for key,period,cap in rows:
                row=db.execute("SELECT used FROM quota WHERE bucket=? AND period=?",(key,period)).fetchone()
                if row and row[0]>=cap:
                    return False
            db.executemany("INSERT INTO quota VALUES (?,?,1) ON CONFLICT(bucket,period) DO UPDATE SET used=used+1",[(k,p) for k,p,_ in rows])
            return True


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def reply(self, status, body):
        data=json.dumps(body,ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type","application/json; charset=utf-8")
        self.send_header("Content-Length",str(len(data)))
        self.send_header("Cache-Control","no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path!="/pricing/v1/health":
            return self.reply(404,{})
        ops=self.server.ops
        self.reply(200,{"service":"PricePilot","protocol":1,"model_configured":bool(ops.gpt_key),"market_configured":bool(ops.market_key)})

    def do_POST(self):
        operation=self.path.removeprefix("/pricing/v1/")
        if self.path!="/pricing/v1/"+operation or operation not in ("dialogue","market","scan","search","advice","label_search"):
            return self.reply(404,{})
        device=self.headers.get("X-PricePilot-Install","")
        if not re.fullmatch("[0-9a-f]{32}",device): return self.reply(400,{})
        if self.headers.get_content_type()!="application/json": return self.reply(415,{})
        if not (self.server.ops.market_key if operation=="market" else self.server.ops.gpt_key):
            return self.reply(503,{"error":"服务尚未启用"})
        try:
            size=int(self.headers.get("Content-Length","0"))
            if not 0<size<=(6100000 if operation=="scan" else 64000):
                return self.reply(413,{})
            # The production proxy overwrites this header and the listener is loopback only.
            peer=ipaddress.ip_address(self.headers.get("X-Real-IP",self.client_address[0])).compressed
            peer=hashlib.sha256(peer.encode()).hexdigest()
        except ValueError:
            return self.reply(400,{})
        if not self.server.slots.acquire(blocking=False):
            return self.reply(429,{})
        stream=False
        try:
            self.connection.settimeout(25)
            body=json.loads(self.rfile.read(size))
            if not isinstance(body,dict): return self.reply(400,{})
            if not self.server.limits.reserve(peer,device): return self.reply(429,{})
            stream=self.headers.get("Accept")=="application/x-ndjson"
            if stream:
                self.send_response(200)
                self.send_header("Content-Type","application/x-ndjson")
                self.send_header("Cache-Control","no-store")
                self.send_header("X-Accel-Buffering","no")
                self.end_headers()
            with activity.observe(self.event) if stream else contextlib.nullcontext():
                result=self.server.ops.run(operation,body)
            if stream: self.event({"type":"result","value":result})
            else: self.reply(200,{"value":result})
        except (BrokenPipeError,ConnectionResetError,TimeoutError):
            return
        except (ValueError,KeyError,TypeError,IndexError):
            if stream: self.event({"type":"error"})
            else: self.reply(400,{"error":"资料格式无效或暂时无法处理"})
        except Exception:
            if stream: self.event({"type":"error"})
            else: self.reply(502,{"error":"上游服务暂不可用"})
        finally:
            self.server.slots.release()

    def event(self,item):
        self.wfile.write((json.dumps(item,ensure_ascii=False)+"\n").encode())
        self.wfile.flush()


def server(port, db, daily):
    srv=ThreadingHTTPServer(("127.0.0.1",port),Handler)
    srv.ops=Operations()
    srv.slots=threading.BoundedSemaphore(4)
    srv.limits=Limits(db,daily)
    return srv


if __name__=="__main__":
    os.environ["PRICEPILOT_MANAGED_PROVIDER"]="1"
    service=server(int(os.getenv("PORT","8879")),os.environ["PRICEPILOT_QUOTA_DB"],int(os.getenv("PRICEPILOT_DAILY_CALLS","200")))
    service.serve_forever()
