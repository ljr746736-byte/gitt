"""Merchant-visible tool events and the provider's optional public summary."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from threading import Lock
from urllib.parse import urlsplit

_current = ContextVar("merchant_activity",default=None)

def safe_link(url):
    try:
        p=urlsplit(url)
        return isinstance(url,str) and len(url)<=2500 and p.scheme in ("https","http") and p.hostname and not p.username and not p.password and not any(c.isspace() or c=="\\" for c in url)
    except (ValueError,TypeError,AttributeError):
        return False

class Timeline:
    def __init__(self,send):
        self.events=[]
        self.send=send
        self.lock=Lock()

    def add(self,title,detail="",url="",section=None):
        with self.lock:
            if section:
                if self.events and self.events[-1].get("section")==section:
                    row=self.events[-1]
                    if len(row["detail"])>=1800:
                        return
                    row["detail"]=(row["detail"]+detail)[:1800]
                else:
                    row=None
            else:
                row=None
            if row is None:
                if len(self.events)>=65:
                    return
                row={"title":title[:85],"detail":detail[:1800],"at":datetime.now(timezone.utc).isoformat(timespec="seconds")}
                if section: row["section"]=section
                if url and safe_link(url): row["url"]=url
                self.events.append(row)
            self.send({"type":"activity","index":len(self.events)-1,"event":dict(row)})

@contextmanager
def observe(send):
    current=Timeline(send)
    token=_current.set(current)
    try: yield current
    finally: _current.reset(token)

def current():
    return _current.get()

def emit(title,detail="",url="",section=None):
    trail=current()
    if trail:
        trail.add(title,detail,url,section)
