"""Searchable local catalogue of previously retrieved external evidence."""
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from backend.price_history import query_key
from backend.research_activity import safe_link

class Knowledge:
    def __init__(self,path):
        self.path=path
        with closing(sqlite3.connect(path)) as db,db:
            db.execute("""CREATE TABLE IF NOT EXISTS market_evidence(
                product TEXT, source TEXT, url TEXT, kind TEXT, description TEXT, checked TEXT,
                PRIMARY KEY(product,source,url,kind,description))""")

            db.execute("CREATE TABLE IF NOT EXISTS knowledge_imports (name TEXT PRIMARY KEY)")
            if not db.execute("SELECT 1 FROM knowledge_imports WHERE name='quotes-v1'").fetchone():
                snapshots=db.execute("SELECT provider,query,checked_at,offers_json,kind FROM market_snapshots")
                for provider,query,stamp,raw,kind in snapshots:
                    self._save_snapshot(db,{"provider":provider,"query":query,"checked_at":stamp,"offers":json.loads(raw),"kind":kind})
                db.execute("INSERT INTO knowledge_imports VALUES('quotes-v1')")

    def _save_snapshot(self,db,snap):
        rows=[]
        for r in snap["offers"]:
            if not r.get("title") or (r.get("url") and not safe_link(r["url"])): continue
            detail=(r.get("point") or r.get("description") or
                    (f"{r.get('price_type','报价')} ¥{r['price']:g}" if r.get("price") else "商品资料"))
            rows.append((query_key(snap["query"]).replace(" ",""),r.get("source") or snap["provider"],r.get("url",""),
                         snap["kind"],r["title"]+" · "+detail+(" · "+r["conditions"] if r.get("conditions") else ""),snap["checked_at"]))
        self._write(db,rows)

    def remember_snapshot(self,snap):
        with closing(sqlite3.connect(self.path)) as db,db:
            self._save_snapshot(db,snap)

    @staticmethod
    def _write(db,records):
        db.executemany("""INSERT INTO market_evidence VALUES(?,?,?,?,?,?) ON CONFLICT DO UPDATE SET
            checked=MAX(checked,excluded.checked)""",records)

    def save(self,query,result):
        checked=datetime.now(timezone.utc).isoformat(timespec="seconds")
        product=query_key(query).replace(" ","")
        records=[(product,r["source"],r.get("url",""),r["kind"],
                  r["title"]+" · "+r["detail"]+(" · "+r["conditions"] if r.get("conditions") else ""),r["checked_at"])
                 for r in result["items"] if not r.get("url") or safe_link(r["url"])]
        for item in result.get("web_evidence",[]):
            for src in item["sources"]:
                if safe_link(src["url"]):
                    records.append((product,src["title"],src["url"],"web",item["text"],checked))
        with closing(sqlite3.connect(self.path)) as db,db:
            self._write(db,records)
        return len(records)

    def find(self,query):
        term=query_key(query).replace(" ","")
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory=sqlite3.Row
            rows=db.execute("""SELECT * FROM market_evidence WHERE instr(product,?)>0 OR instr(description,?)>0
                ORDER BY checked DESC,product,source LIMIT 25""",(term,term)).fetchall()
        return [dict(row) for row in rows]
