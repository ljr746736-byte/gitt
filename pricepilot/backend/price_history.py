"""Verified numeric quotes and query snapshots for the on-device market price history."""
import json
import sqlite3
import unicodedata
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation


def query_key(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def cny_amount(value):
    if isinstance(value, bool) or value is None:
        return None
    text = str(value).strip().removeprefix("¥").removeprefix("￥").removesuffix("元").strip()
    try:
        result = Decimal(text)
    except InvalidOperation:
        return None
    if not result.is_finite() or not 0 < result <= 10_000_000 or result != result.quantize(Decimal("0.01")):
        return None
    return float(result)


class PriceHistory:
    def __init__(self, database):
        self.database = database
        with closing(sqlite3.connect(database)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS market_snapshots(
                id INTEGER PRIMARY KEY, provider TEXT NOT NULL, query TEXT NOT NULL,
                query_key TEXT NOT NULL, checked_at TEXT NOT NULL, offers_json TEXT NOT NULL)""")
            columns = {r[1] for r in db.execute("PRAGMA table_info(market_snapshots)")}
            if "kind" not in columns:
                db.execute("ALTER TABLE market_snapshots ADD COLUMN kind TEXT NOT NULL DEFAULT 'product'")
            db.execute("""CREATE INDEX IF NOT EXISTS market_snapshots_query
                ON market_snapshots(provider,query_key,id DESC)""")

    def save(self, provider, query, offers, kind="product"):
        checked = datetime.now(timezone.utc).isoformat(timespec="seconds")
        data = json.dumps(offers, ensure_ascii=False, allow_nan=False)
        with closing(sqlite3.connect(self.database)) as db, db:
            cursor = db.execute("""INSERT INTO market_snapshots
                (provider,query,query_key,checked_at,offers_json,kind) VALUES(?,?,?,?,?,?)""",
                (provider, query, query_key(query), checked, data, kind))
            snapshot_id = cursor.lastrowid
        return {"id": snapshot_id, "provider": provider, "query": query, "checked_at": checked, "kind": kind, "offers": offers}

    def recent(self, provider, query=None, limit=20, kinds=None):
        sql = "SELECT id,provider,query,checked_at,offers_json,kind FROM market_snapshots WHERE provider=?"
        params = [provider]
        if query is not None:
            sql += " AND query_key=?"
            params.append(query_key(query))
        if kinds:
            sql += " AND kind IN (" + ",".join("?" for _ in kinds) + ")"
            params.extend(kinds)
        with closing(sqlite3.connect(self.database)) as db:
            rows = db.execute(sql + " ORDER BY id DESC LIMIT ?", [*params, limit]).fetchall()
        return [{"id": i, "provider": p, "query": q, "checked_at": t, "kind": kind, "offers": json.loads(data)}
                for i, p, q, t, data, kind in rows]

    def reference(self, snapshot_id, index):
        with closing(sqlite3.connect(self.database)) as db:
            row = db.execute("SELECT provider,query,checked_at,offers_json,kind FROM market_snapshots WHERE id=?",
                             (snapshot_id,)).fetchone()
        if not row or row[4] not in ("product", "deal"):
            raise ValueError("请选择一条商品报价")
        offers = json.loads(row[3])
        if not 0 <= index < len(offers):
            raise ValueError("找不到该条报价，请重新查询")
        return {**offers[index], "provider": row[0], "query": row[1], "checked_at": row[2]}
