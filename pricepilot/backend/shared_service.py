"""Public connection settings for the team's pricing service. No provider keys."""
from http.client import HTTPSConnection, HTTPException
import json
import os
import sqlite3
import uuid
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

from backend import research_activity as activity

# Set by the operator when building the distribution. Customers need no setup.
PUBLIC_SERVICE_URL = "https://202.182.104.194:8443"


class Unavailable(ValueError):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class QuickConnect(HTTPSConnection):
    def connect(self):
        # A missing network should not hold up the local price calculation.
        read_timeout = self.timeout
        self.timeout = min(read_timeout, 5)
        try:
            super().connect()
        finally:
            self.timeout = read_timeout
        self.sock.settimeout(read_timeout)


class SharedHTTPS(HTTPSHandler):
    def https_open(self, request):
        return self.do_open(QuickConnect, request, context=self._context)


def https_origin(url):
    p = urlsplit(url)
    if p.scheme != "https" or not p.hostname or p.username or p.password or p.query or p.fragment or p.path not in ("", "/") or any(c.isspace() or c == chr(92) for c in url):
        raise ValueError("共享服务需要有效的 HTTPS 地址")
    return url.rstrip("/")


class Service:
    def __init__(self, url, database):
        self.origin = https_origin(url)
        self.open = build_opener(NoRedirect(), SharedHTTPS()).open
        with sqlite3.connect(database) as db:
            db.execute("CREATE TABLE IF NOT EXISTS service_install (slot INTEGER PRIMARY KEY, id TEXT NOT NULL)")
            db.execute("INSERT OR IGNORE INTO service_install VALUES (1,?)", (uuid.uuid4().hex,))
            self.install_id = db.execute("SELECT id FROM service_install WHERE slot=1").fetchone()[0]

    @classmethod
    def configured(cls, database):
        url = os.environ.get("PRICEPILOT_SERVICE_URL", PUBLIC_SERVICE_URL)
        return cls(url, database) if url else None

    def call(self, operation, payload):
        stream = activity.current() is not None
        headers = {"Content-Type": "application/json", "X-PricePilot-Install": self.install_id,
                   "Accept": "application/x-ndjson" if stream else "application/json"}
        req = Request(self.origin + "/pricing/v1/" + operation, data=json.dumps(payload, ensure_ascii=False).encode(), headers=headers)
        try:
            with self.open(req, timeout=255) as res:
                if res.headers.get_content_type() == "application/x-ndjson":
                    prior = {}
                    for _ in range(4096):
                        line = res.readline(1024*1024+1)
                        if not line or len(line)>1024*1024:
                            break
                        item = json.loads(line)
                        if item.get("type") == "result":
                            return item["value"]
                        if item.get("type") == "error":
                            break
                        if item.get("type") == "activity":
                            event = item["event"]
                            detail = event.get("detail","")
                            section = event.get("section")
                            if section:
                                accumulated = detail
                                detail = detail.removeprefix(prior.get(section,""))
                                prior[section] = accumulated
                            activity.emit(event["title"], detail, event.get("url",""), section)
                else:
                    return json.loads(res.read(2*1024*1024+1))["value"]
        except HTTPError as exc:
            if exc.code == 429:
                raise Unavailable("团队共享额度或调用频率已达上限，可稍后重试。") from None
        except (URLError, HTTPException, OSError, ValueError, KeyError, TypeError):
            pass
        raise Unavailable("共享服务暂时不可用，可稍后重试；本机试算仍可用。")
