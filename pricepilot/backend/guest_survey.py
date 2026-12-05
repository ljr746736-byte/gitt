"""Optional in-store survey listener. Only the shared poll is accessible here."""
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from html import escape
import ipaddress
import re
import secrets
import socket
import threading
import time
from urllib.parse import parse_qs


def lan_address():
    for item in socket.getaddrinfo(socket.gethostname(),None,socket.AF_INET):
        address=ipaddress.ip_address(item[4][0])
        if any(address in subnet for subnet in map(ipaddress.ip_network,("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16"))):
            return str(address)
    raise ValueError("未找到店内 Wi-Fi 地址。可以直接在这台设备上让顾客作答。")


class GuestSurvey:
    def __init__(self, polls):
        self.polls=polls
        self.server=None
        self.key=None
        self.deadline=0

    def start(self, key, address=None):
        if self.server and self.key==key and time.monotonic()<self.deadline:
            return self.url
        self.stop()
        address=address or lan_address()
        try:
            server=ThreadingHTTPServer((address,0),GuestHandler)
        except OSError as exc:
            raise ValueError("未能开启店内连接，可直接在本机询价") from exc
        self.key=key
        self.deadline=time.monotonic()+7200
        self.server=server
        self.url=f"http://{address}:{server.server_port}/s/{key}"
        server.polls=self.polls
        server.key=key
        server.deadline=self.deadline
        server.authority=f"{address}:{server.server_port}"
        threading.Thread(target=server.serve_forever,daemon=True).start()
        return self.url

    def stop(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server=None
        self.key=None


class GuestHandler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def serve(self, post):
        guest=self.server
        if self.headers.get("Host")!=self.server.authority or self.path!="/s/"+str(guest.key) or time.monotonic()>=guest.deadline:
            return self.send_error(HTTPStatus.NOT_FOUND)
        cookie=SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie",""))
        except ValueError:
            return self.send_error(HTTPStatus.BAD_REQUEST)
        entry=cookie.get("pricepoll")
        ticket=entry.value if entry and re.fullmatch("[A-Za-z0-9_-]{32}",entry.value) else None
        try:
            if post:
                if not ticket or self.headers.get("Origin") not in (None,"http://"+self.server.authority):
                    return self.send_error(HTTPStatus.FORBIDDEN)
                size=int(self.headers.get("Content-Length","0"))
                if self.headers.get_content_type()!="application/x-www-form-urlencoded" or not 0<size<=128:
                    return self.send_error(HTTPStatus.BAD_REQUEST)
                choice=parse_qs(self.rfile.read(size).decode("ascii")).get("vote")
                if choice not in (["yes"],["no"]):
                    raise ValueError("请选择愿意或暂时不买")
                guest.polls.vote(guest.key,ticket,choice==["yes"])
            ticket=ticket or secrets.token_urlsafe(24)
            ballot=guest.polls.ballot(guest.key,ticket)
            if ballot["done"]:
                content="<h1>谢谢，已记录</h1><p>可以关闭此页。</p>"
            else:
                content=(f"<p>匿名询价</p><h1>{escape(ballot['product'])}</h1><h2>如果卖 {ballot['price']:g} 元，你今天愿意买吗？</h2>"
                         "<form method=post><button name=vote value=yes>愿意买</button> <button name=vote value=no>暂时不买</button></form><p>仅记录购买意愿，无需下单或付款。</p>")
        except (ValueError,UnicodeError) as exc:
            content="<h1>本次未记录新回答</h1><p>"+escape(str(exc))+"</p>"
        body=('<!doctype html><html lang="zh-CN"><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>顾客询价</title>'
              '<style>body{font:18px/1.7 system-ui;margin:12vh auto;padding:1.5rem;max-width:30rem;color:#173f35}button{font-size:18px;padding:12px 22px;border:1px solid #376756;border-radius:9px;background:white}button:first-child{background:#1b5847;color:white}</style>'+content+"</html>").encode()
        self.send_response(200)
        self.send_header("Content-Type","text/html; charset=utf-8")
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store")
        self.send_header("Content-Security-Policy","default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'")
        self.send_header("Referrer-Policy","no-referrer")
        if ticket:
            self.send_header("Set-Cookie",f"pricepoll={ticket}; Path=/s/{guest.key}; Max-Age=86400; HttpOnly; SameSite=Strict")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.serve(False)

    def do_POST(self):
        self.serve(True)
