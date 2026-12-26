#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
公开短信浏览 - 本地同步服务（多平台版）
只用 Python 标准库。白名单代理多个公开接码网站，绕开浏览器跨域限制，并做短缓存。
"""
import http.server
import socketserver
import urllib.request
import urllib.parse
import json
import os
import sys
import time
import socket
import threading
import webbrowser

HOST = "127.0.0.1"
PREFERRED_PORT = 8765

# 允许代理的数据源域名（主域及 www 子域）
ALLOWED_DOMAINS = {
    "receive-sms.io",
    "sms8.org",
    "sms-ol.com",
    "smspinverify.com",
    "temp-number.com",
}

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

CACHE = {}
CACHE_LOCK = threading.Lock()


def host_allowed(hostname: str) -> bool:
    if not hostname:
        return False
    h = hostname.lower()
    if h.startswith("www."):
        h = h[4:]
    return h in ALLOWED_DOMAINS


def cache_ttl(parsed) -> int:
    path = parsed.path.lower()
    query = parsed.query.lower()
    # 短信详情：/number/、/phone/、末段纯数字，或 ?number=
    is_message = (
        "/number/" in path
        or "/phone/" in path
        or path.rstrip("/").split("/")[-1].isdigit()
        or "number=" in query
    )
    if is_message:
        return 8
    # 号码/国家列表
    if any(k in path for k in ("country", "free-number", "temporary-numbers", "countries")):
        return 25
    return 300


def is_port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex((HOST, port)) != 0


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=BASE_DIR, **kwargs)

    def log_message(self, fmt, *args):
        try:
            sys.stdout.write("[%s] %s\n" % (time.strftime("%H:%M:%S"), fmt % args))
            sys.stdout.flush()
        except Exception:
            pass

    def end_headers(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Private-Network", "true")
        super().end_headers()

    def do_OPTIONS(self):
        self.send_response(204)
        self.end_headers()

    def send_json(self, code: int, obj: dict):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except Exception:
            pass

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/api/health":
            self.send_json(200, {"ok": True, "sources": sorted(ALLOWED_DOMAINS), "time": int(time.time())})
            return
        if parsed.path == "/api/fetch":
            qs = urllib.parse.parse_qs(parsed.query)
            self.proxy(qs.get("url", [""])[0])
            return
        if parsed.path == "/":
            self.path = "/index.html"
        return super().do_GET()

    def proxy(self, target: str):
        if not target:
            self.send_json(400, {"error": "missing url"})
            return
        u = urllib.parse.urlparse(target)
        if u.scheme != "https" or not host_allowed(u.hostname):
            self.send_json(403, {"error": "该地址不在允许的数据源白名单内"})
            return

        now = time.time()
        with CACHE_LOCK:
            hit = CACHE.get(target)
            if hit and hit[0] > now:
                _, body, ctype = hit
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("X-Cache", "HIT")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

        req = urllib.request.Request(
            target,
            headers={
                "User-Agent": UA,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                "Cache-Control": "no-cache",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                body = resp.read()
                ctype = resp.headers.get("Content-Type", "text/html; charset=utf-8")
                status = resp.status
        except Exception as e:
            self.log_message("源站请求失败: %s", e)
            self.send_json(502, {"error": "抓取失败: %s" % e})
            return

        ttl = cache_ttl(u)
        with CACHE_LOCK:
            CACHE[target] = (now + ttl, body, ctype)
            if len(CACHE) > 300:
                expired = [k for k, v in CACHE.items() if v[0] < now]
                for k in expired[:100]:
                    CACHE.pop(k, None)

        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("X-Cache", "MISS")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except Exception:
            pass


class ThreadingServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main():
    port = PREFERRED_PORT
    if not is_port_free(port):
        try:
            with urllib.request.urlopen(f"http://{HOST}:{port}/api/health", timeout=1.5) as r:
                if r.status == 200:
                    url = f"http://{HOST}:{port}/"
                    print("服务已经在运行，直接打开浏览器：", url)
                    if not os.environ.get("NO_BROWSER"):
                        webbrowser.open(url)
                    time.sleep(1)
                    return
        except Exception:
            pass
        for p in range(PREFERRED_PORT + 1, PREFERRED_PORT + 10):
            if is_port_free(p):
                port = p
                break
        else:
            print("端口被占用，请关闭旧的黑窗口后重试。")
            input("按回车键退出...")
            return

    server = ThreadingServer((HOST, port), Handler)
    url = f"http://{HOST}:{port}/"
    print("=" * 58)
    print("  公开短信浏览 本地同步服务（多平台版）已启动")
    print("  地址：", url)
    print("  这个黑窗口不要关，关了网页就无法同步。")
    print("=" * 58)
    if not os.environ.get("NO_BROWSER"):
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")


if __name__ == "__main__":
    main()
