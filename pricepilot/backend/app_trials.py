"""Anonymous, device-local shop trials. This evidence is separate from product pricing."""
import json
import sqlite3
import uuid
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone

ROLES = ("店主", "店员", "其他")
TASK = ("独立完成", "有人协助", "未完成")
AGAIN = ("愿意", "还没决定", "不愿意")
RATINGS = {
    "clarity": ("清楚", "一般", "看不明白"),
    "ease": ("顺手", "一般", "操作困难"),
    "value": ("能帮我决定", "还要再试", "没帮上忙"),
}

class AppTrials:
    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS app_trials (
                id TEXT PRIMARY KEY, created TEXT NOT NULL, response TEXT NOT NULL)""")

    def record(self, body):
        try:
            rid = str(uuid.UUID(str(body.get("id"))))
        except ValueError:
            raise ValueError("试用编号无效，请重新打开表单") from None
        role, outcome = body.get("role"), body.get("outcome")
        if role not in ROLES or outcome not in ("declined","tried"):
            raise ValueError("请选择受访者的角色和试用状态")
        result = {"role":role,"outcome":outcome}
        if outcome=="tried":
            if body.get("task") not in TASK or body.get("again") not in AGAIN:
                raise ValueError("请选择任务完成情况以及下次使用意愿")
            result.update(task=body["task"],again=body["again"])
            for key, options in RATINGS.items():
                v=body.get(key)
                if v not in (None,"") and v not in options:
                    raise ValueError("评价选项无效")
                if v: result[key]=v
        note=body.get("note","")
        if not isinstance(note,str) or len(note.strip())>160:
            raise ValueError("备注限160字")
        result["note"]=note.strip()
        encoded=json.dumps(result,ensure_ascii=False)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT OR IGNORE INTO app_trials VALUES(?,?,?)",
                       (rid,datetime.now(timezone.utc).isoformat(timespec="seconds"),encoded))
            if db.execute("SELECT response FROM app_trials WHERE id=?",(rid,)).fetchone()[0]!=encoded:
                raise ValueError("这份试用记录已保存，请另开一份")
        return self.summary()

    def summary(self):
        with closing(sqlite3.connect(self.path)) as db:
            records=[json.loads(row[0]) for row in db.execute("SELECT response FROM app_trials ORDER BY rowid DESC")]
        tried=[r for r in records if r["outcome"]=="tried"]
        return {"invited":len(records),"tried":len(tried),"declined":len(records)-len(tried),
                "again":dict(Counter(r["again"] for r in tried)),
                "task":dict(Counter(r["task"] for r in tried)),
                "ratings":{k:dict(Counter(r[k] for r in tried if k in r)) for k in RATINGS},
                "recent":records[:12]}
