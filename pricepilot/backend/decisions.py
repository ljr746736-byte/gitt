"""A store decision records a reviewed report; it never changes a channel price."""
import hashlib
import json
import uuid
from datetime import datetime, timezone


def report_id(report):
    if not report:
        return None
    data=json.dumps(report,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()
    return hashlib.sha256(data).hexdigest()


def latest(state, key):
    return next((d for d in reversed(state.get("decisions", [])) if d["report_id"] == key), None)


def record(state, payload):
    report=state.get("last_report")
    key=report_id(report)
    if not key or payload.get("report_id") != key:
        raise ValueError("报告已变化，请刷新并核对最新报告")
    outcome=payload.get("outcome")
    price=payload.get("price")
    if outcome=="accept":
        candidates=report["simulation"]["candidate_results"]
        decision = report.get("business_answer") or {}
        if decision.get("type") == "price_decision":
            candidates = [{"price":r["price"], "feasible":r["eligible"]} for r in decision["rows"]]
        if type(price) not in (int,float) or not any(r["feasible"] and r["price"]==price for r in candidates):
            raise ValueError("请从已达到贡献底线的候选售价中选择")
    elif outcome=="defer" and price is None:
        pass
    else:
        raise ValueError("请选择试卖价或暂缓决定")
    last=latest(state,key)
    if last and (last["outcome"], last["price"]) == (outcome,price):
        return last
    item={"decision_id":str(uuid.uuid4()), "report_id":key, "recorded_at":datetime.now(timezone.utc).isoformat(),
          "outcome":outcome, "price":price, "currency":"CNY", "model_version":(report.get("business_answer") or {}).get("model_revision", "team-engine/94b5668"),
          "is_simulated":bool(report.get("team_import",{}).get("is_simulated")), "auto_execute":False}
    state.setdefault("decisions",[]).append({**item,"report_snapshot":report})
    return item


def public(item):
    return {k:v for k,v in item.items() if k!="report_snapshot"} if item else None
