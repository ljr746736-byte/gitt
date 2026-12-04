"""Optional local Ollama question routing for the PricePilot offline demo."""
import json
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.parse import urlsplit
from threading import Timer
import os

PORT = 8767
ENTRY = Path(__file__).with_name("PricePilot-Retail.html")
INTENTS = ["quote", "price", "cost", "gap", "next"]
MODEL = os.environ.get("PRICEPILOT_MODEL", "qwen3.5:4b")

def intent_for(question):
    system = ("你是服装定价工作台的问题分类器。只从 quote 报价/同款、price 建议售价、cost 成本、"
              "gap 换价需要的销量、next 成交后下一步中选一个意图，以 JSON 对象 intent 回答。")
    body = {"model": MODEL, "messages": [{"role":"system","content":system},
            {"role":"user","content":question}], "stream":False,
            "format":{"type":"object","properties":{"intent":{"type":"string","enum":INTENTS}},"required":["intent"]},
            "options":{"temperature":0,"num_predict":80}}
    req = Request("http://127.0.0.1:11434/api/chat", data=json.dumps(body).encode(),
                  headers={"Content-Type":"application/json"})
    with urlopen(req, timeout=20) as resp:
        payload = json.load(resp)
    intent = json.loads(payload["message"]["content"])["intent"]
    if intent not in INTENTS:
        raise ValueError("unexpected intent")
    return intent

class Server(BaseHTTPRequestHandler):
    def respond(self, code, body, mime):
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control","no-store")
        self.end_headers()
        self.wfile.write(body)

    def allowed_host(self):
        return self.headers.get("Host")==f"127.0.0.1:{PORT}"

    def do_GET(self):
        if self.allowed_host() and urlsplit(self.path).path in ("/","/PricePilot-Retail.html") and ENTRY.is_file():
            self.respond(200, ENTRY.read_bytes(), "text/html; charset=utf-8")
        else:
            self.send_error(404)

    def do_POST(self):
        if not self.allowed_host() or self.headers.get("Origin") != f"http://127.0.0.1:{PORT}" or self.path!="/api/intent":
            self.send_error(403)
            return
        try:
            n=int(self.headers.get("Content-Length","0"))
            if not 0<n<=1600:
                raise ValueError()
            question=json.loads(self.rfile.read(n))["question"]
            if not isinstance(question,str) or not 0<len(question.strip())<=220:
                raise ValueError()
        except (ValueError, KeyError, TypeError):
            self.send_error(400)
            return
        try:
            result={"intent":intent_for(question)}
            self.respond(200,json.dumps(result).encode(),"application/json")
        except (OSError,ValueError,KeyError,TypeError):
            self.respond(503,b'{"available":false}',"application/json")

if __name__=="__main__":
    if not ENTRY.exists():
        raise SystemExit("Extract all files next to PricePilot-Retail.html first.")
    server=ThreadingHTTPServer(("127.0.0.1",PORT),Server)
    address=f"http://127.0.0.1:{PORT}/"
    print("PricePilot:",address," | Ollama:",MODEL," | Ctrl+C to stop.",flush=True)
    Timer(0.5,lambda:webbrowser.open(address)).start()
    server.serve_forever()
