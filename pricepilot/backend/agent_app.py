"""Standalone PricePilot Agent MVP. Run: python -m backend.agent_app"""
from __future__ import annotations
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from backend.agent_orchestrator import handle_message
from backend.gpt_dialogue import settings

ROOT=Path(__file__).resolve().parent.parent
HTML=ROOT/"frontend"/"ui-v1.html"


# Backward-compatible deterministic API retained for V0.1 callers and tests.
def analyze(payload: dict) -> dict:
    from backend.price_scenarios import simulate_price_scenarios
    name=str(payload.get("product_name","")).strip()
    if not name: raise ValueError("请填写商品名称")
    try:
        result=simulate_price_scenarios({
            "product_name":name,
            "unit_cost":payload.get("unit_cogs"),
            "other_variable_cost":payload.get("other_variable_cost",0),
            "fee_rate_pct":payload.get("fee_rate",0),
            "fixed_period_cost":payload.get("fixed_period_cost",0),
            "reference_price":payload.get("reference_price"),
            "candidate_prices":[float(x.strip()) for x in str(payload.get("candidate_prices","")).replace("，",",").split(",") if x.strip()],
            "inventory_units":payload.get("inventory"),
            "scenarios":[{"name":"保守","reference_units":float(payload.get("reference_units"))*0.7,"elasticity":float(payload.get("elasticity"))*1.3,"evidence_label":payload.get("demand_evidence","user_assumption")},{"name":"中性","reference_units":payload.get("reference_units"),"elasticity":payload.get("elasticity"),"evidence_label":payload.get("demand_evidence","user_assumption")},{"name":"乐观","reference_units":float(payload.get("reference_units"))*1.2,"elasticity":float(payload.get("elasticity"))*0.7,"evidence_label":payload.get("demand_evidence","user_assumption")}]
        })
    except (TypeError,ValueError) as exc:
        raise ValueError(str(exc))
    rows=[]
    for item in result["candidate_results"]:
        if not item.get("feasible"): continue
        s=item["scenarios"][0]
        rows.append({"price":item["price"],"expected_demand":s["expected_demand"],"expected_sales":s["expected_sales"],"expected_unsold":s["expected_unsold"],"stockout_probability":s["stockout_probability"],"revenue":s["revenue"],"unit_contribution":s["unit_contribution"],"contribution_profit":s["contribution_profit"],"gross_margin_pct":None,"contribution_margin_pct":s["contribution_margin_pct"]})
    if not rows: raise ValueError("没有满足成本底线的候选价格")
    best=max(rows,key=lambda x:x["contribution_profit"])
    from backend.pricing_engine import CostStructure,PriceConstraints,derive_price_floor,break_even_units
    costs=CostStructure(unit_cogs=float(payload["unit_cogs"]),other_variable_cost_per_unit=float(payload.get("other_variable_cost",0)),percentage_fee_rate=float(payload.get("fee_rate",0))/100,fixed_period_cost=float(payload.get("fixed_period_cost",0)))
    return {"product_name":name,"recommended_price":best["price"],"price_floor":result["price_floor"],"break_even_units_at_recommended_price":break_even_units(best["price"],costs),"objective":"期间贡献利润最大化（候选价格集合内）","candidates":rows,"assumptions":result["assumptions"],"human_approval_required":True,"auto_execute":False}

class Handler(BaseHTTPRequestHandler):
    def send_json(self,status,data):
        raw=json.dumps(data,ensure_ascii=False).encode()
        self.send_response(status);self.send_header("Content-Type","application/json; charset=utf-8")
        self.send_header("Content-Length",str(len(raw)));self.send_header("Cache-Control","no-store")
        self.end_headers();self.wfile.write(raw)
    def do_GET(self):
        path=urlsplit(self.path).path
        if path=="/favicon.ico":
            self.send_response(204);self.end_headers();return
        if path=="/api/health":
            key, model, _ = settings()
            return self.send_json(200,{"ok":True,"version":"agent-dialogue-1","model_configured":bool(key),"model":model if key else None})
        if path in ("/","/index.html","/agent.html","/ui-v1.html"):path="/ui-v1.html"
        if path=="/ui-v1.html":
            try:raw=HTML.read_bytes()
            except FileNotFoundError:return self.send_json(500,{"error":"frontend/ui-v1.html not found"})
            self.send_response(200);self.send_header("Content-Type","text/html; charset=utf-8")
            self.send_header("Content-Length",str(len(raw)));self.end_headers();self.wfile.write(raw);return
        return self.send_json(404,{"error":"Not found"})
    def do_POST(self):
        if urlsplit(self.path).path!="/api/agent/message":return self.send_json(404,{"error":"Not found"})
        origin=self.headers.get("Origin")
        if origin and urlsplit(origin).netloc != self.headers.get("Host"):
            return self.send_json(403,{"error":"请从本机 PricePilot 页面使用此接口"})
        if self.headers.get_content_type() != "application/json":
            return self.send_json(415,{"error":"需要 JSON 请求"})
        try:
            size=int(self.headers.get("Content-Length","0"))
            if size<=0 or size>64*1024:raise ValueError("请求为空或超过64KB")
            p=json.loads(self.rfile.read(size))
            if not isinstance(p,dict):raise ValueError("需要 JSON 对象")
            result=handle_message(p.get("session_id"),p.get("message",""),p.get("action","message"),p.get("extra"))
            return self.send_json(200,result)
        except (ValueError, TypeError) as exc:
            return self.send_json(400,{"error":str(exc)})
        except Exception:
            return self.send_json(500,{"error":"本机处理失败，请检查可写空间后重试。"})
    def log_message(self,fmt,*args):print("[PricePilot Agent]",fmt%args)

def main():
    server=ThreadingHTTPServer(("127.0.0.1",8770),Handler)
    print("PricePilot Agent running at http://127.0.0.1:8770")
    server.serve_forever()

if __name__=="__main__":main()
