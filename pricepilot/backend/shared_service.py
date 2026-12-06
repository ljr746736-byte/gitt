"""Public connection settings for the team's pricing service. No provider keys."""
from contextlib import contextmanager
from contextvars import ContextVar
from queue import Empty, Queue
from threading import BoundedSemaphore, Event, Thread
from time import monotonic
from http.client import HTTPSConnection, HTTPException
import json
import os
import ssl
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


CHAT_ONLINE_SECONDS = 35
_chat_deadline = ContextVar("chat_deadline", default=None)


@contextmanager
def chat_time_budget(seconds=None):
    """Share one wall-clock budget across model, price lookup and web requests."""
    token = _chat_deadline.set(monotonic() + (CHAT_ONLINE_SECONDS if seconds is None else seconds))
    try:
        yield
    finally:
        _chat_deadline.reset(token)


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
        self.chat_slots = BoundedSemaphore(3)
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
        deadline = _chat_deadline.get()
        if deadline is None:
            return self._exchange(operation, payload, stream, 255, activity.emit, lambda: False)

        # Socket timeouts reset on each read. A stream can drip progress forever.
        # Only this worker performs I/O; it never writes conversation state.
        remaining = deadline - monotonic()
        timeout_message = "联网查询未及时完成，先按已知资料回答。"
        if remaining <= 0:
            raise Unavailable(timeout_message)
        if not self.chat_slots.acquire(blocking=False):
            raise Unavailable("这台设备仍有联网请求进行中，请稍后再试。")
        messages = Queue()
        stopped = Event()

        def progress(*args):
            if not stopped.is_set():
                messages.put(("progress", args))

        def exchange():
            try:
                value = self._exchange(operation, payload, stream, remaining, progress, stopped.is_set)
                messages.put(("result", value))
            except Exception as exc:
                messages.put(("error", exc))
            finally:
                self.chat_slots.release()

        try:
            Thread(target=exchange, daemon=True).start()
            while monotonic() < deadline:
                try:
                    kind, item = messages.get(timeout=max(0, deadline - monotonic()))
                except Empty:
                    break
                if kind == "result":
                    return item
                if kind == "error":
                    raise item
                activity.emit(*item)
            raise Unavailable(timeout_message)
        finally:
            stopped.set()

    def _exchange(self, operation, payload, stream, timeout, emit, stopped):
        headers = {"Content-Type": "application/json", "X-PricePilot-Install": self.install_id,
                   "Accept": "application/x-ndjson" if stream else "application/json"}
        req = Request(self.origin + "/pricing/v1/" + operation, data=json.dumps(payload, ensure_ascii=False).encode(), headers=headers)
        try:
            with self.open(req, timeout=timeout) as res:
                if res.headers.get_content_type() == "application/x-ndjson":
                    prior = {}
                    for _ in range(4096):
                        if stopped():
                            break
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
                            emit(event["title"], detail, event.get("url",""), section)
                else:
                    return json.loads(res.read(2*1024*1024+1))["value"]
        except HTTPError as exc:
            if exc.code == 429:
                raise Unavailable("团队共享额度或调用频率已达上限，可稍后重试。") from None
            if exc.code in (502, 503, 504):
                raise Unavailable(f"团队服务返回 {exc.code}，请稍后重试或联系维护者检查上游服务。") from None
        except URLError as exc:
            if isinstance(exc.reason, ssl.SSLCertVerificationError):
                raise Unavailable("未能验证团队服务器的 HTTPS 证书，请维护者核对服务地址和证书。") from None
            raise Unavailable("这台设备未连上团队服务，请检查网络连接后重试。") from None
        except (HTTPException, OSError, ValueError, KeyError, TypeError):
            pass
        raise Unavailable("共享服务暂时不可用，可稍后重试；本机试算仍可用。")
