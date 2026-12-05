"""Single-price, anonymous willingness survey scoped to one merchant's product."""
import math
import secrets
import sqlite3
from contextlib import closing
from backend.retail_evidence import amount

SCHEMA = """
CREATE TABLE IF NOT EXISTS pp_poll (
 id TEXT PRIMARY KEY, session TEXT NOT NULL, product TEXT NOT NULL, identity TEXT NOT NULL,
 p1 INTEGER NOT NULL,p2 INTEGER NOT NULL,p3 INTEGER NOT NULL, open INTEGER NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS pp_current_poll ON pp_poll(session) WHERE open=1;
CREATE TABLE IF NOT EXISTS pp_ballot (
 poll TEXT NOT NULL, ticket TEXT NOT NULL, price INTEGER NOT NULL, vote INTEGER,
 PRIMARY KEY(poll,ticket));
"""


def identity(product):
    import json
    return json.dumps([product.get(k) or "" for k in ("name","brand","style_code")],ensure_ascii=False)


def wilson(yes, n):
    if n==0:
        return None
    p=yes/n
    den=1+1.96**2/n
    center=(p+1.96**2/(2*n))/den
    width=1.96*math.sqrt(p*(1-p)/n+1.96**2/(4*n*n))/den
    return [max(0,round(100*(center-width),1)),min(100,round(100*(center+width),1))]


class Polls:
    def __init__(self, path):
        self.path=path
        with closing(self.connect()) as db:
            db.executescript(SCHEMA)

    def connect(self):
        db=sqlite3.connect(self.path,timeout=8)
        db.row_factory=sqlite3.Row
        return db

    def create(self, sid, product, prices):
        if not product.get("name"):
            raise ValueError("请先录入这件商品的名称")
        if not isinstance(prices,list) or len(prices)!=3:
            raise ValueError("请填写三个不同的正数售价")
        cents=sorted(int(amount(p,"询价")*100) for p in prices)
        if not cents[0] or len(set(cents))!=3:
            raise ValueError("请填写三个不同的正数售价")
        key=secrets.token_urlsafe(18)
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            existing=db.execute("SELECT * FROM pp_poll WHERE session=? AND open=1",(sid,)).fetchone()
            if existing and existing["identity"]==identity(product):
                if list(existing[k] for k in ("p1","p2","p3"))!=cents:
                    raise ValueError("已有进行中的调查，修改价格前请结束本轮")
                return existing["id"]
            db.execute("UPDATE pp_poll SET open=0 WHERE session=? AND open=1",(sid,))
            db.execute("INSERT INTO pp_poll VALUES(?,?,?,?,?,?,?,1)",(key,sid,product["name"],identity(product),*cents))
        return key

    def summary(self, sid, product):
        with closing(self.connect()) as db:
            row=db.execute("SELECT rowid,* FROM pp_poll WHERE session=? AND identity=? ORDER BY rowid DESC LIMIT 1",
                           (sid,identity(product))).fetchone()
            if not row:
                return None
            groups=[]
            for k in ("p1","p2","p3"):
                n,yes=db.execute("SELECT COUNT(vote),COALESCE(SUM(vote),0) FROM pp_ballot WHERE poll=? AND price=?",(row["id"],row[k])).fetchone()
                groups.append(dict(price=row[k]/100,n=n,yes=yes,interval=wilson(yes,n)))
            return dict(id=row["id"],product=row["product"],open=bool(row["open"]),groups=groups)

    def end(self, sid, key):
        with closing(self.connect()) as db, db:
            db.execute("UPDATE pp_poll SET open=0 WHERE session=? AND id=?",(sid,key))

    def ballot(self, key, ticket):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            poll=db.execute("SELECT * FROM pp_poll WHERE id=? AND open=1",(key,)).fetchone()
            if not poll:
                raise ValueError("这份调查已结束")
            row=db.execute("SELECT price,vote FROM pp_ballot WHERE poll=? AND ticket=?",(key,ticket)).fetchone()
            if row:
                return dict(product=poll["product"],price=row["price"]/100,done=row["vote"] is not None)
            counts=dict(db.execute("SELECT price,count(*) FROM pp_ballot WHERE poll=? GROUP BY price",(key,)).fetchall())
            if sum(counts.values())>=10000:
                raise ValueError("本轮已满，请店主结束本轮调查")
            levels=[poll[k] for k in ("p1","p2","p3")]
            minimum=min(counts.get(p,0) for p in levels)
            price=secrets.choice([p for p in levels if counts.get(p,0)==minimum])
            db.execute("INSERT INTO pp_ballot VALUES(?,?,?,NULL)",(key,ticket,price))
            return dict(product=poll["product"],price=price/100,done=False)

    def vote(self, key, ticket, yes):
        if type(yes) is not bool:
            raise ValueError("请选择愿意或暂时不买")
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("SELECT b.vote,p.open FROM pp_ballot b JOIN pp_poll p ON p.id=b.poll WHERE b.poll=? AND b.ticket=?",(key,ticket)).fetchone()
            if not row or not row["open"]:
                raise ValueError("已结束或缺少分组记录，请重新打开调查")
            if row["vote"] is None:
                db.execute("UPDATE pp_ballot SET vote=? WHERE poll=? AND ticket=?",(int(yes),key,ticket))
            elif row["vote"]!=int(yes):
                raise ValueError("这次回答已记录，请勿重复提交")


def report_text(poll):
    if not poll:
        return "这件商品尚未开始三档询价。"
    parts=[]
    for group in poll["groups"]:
        parts.append(f"{group['price']:g} 元 {group['yes']}/{group['n']} 人愿买" if group["n"] else f"{group['price']:g} 元尚无回答")
    return "；".join(parts)+"。这是口头意愿；要判断降价能否多赚钱，请记录同一批客流的实付、折扣和退货。"
