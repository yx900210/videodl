#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""视频下载统一入口(仅 Python 标准库,零依赖)。

启动:python3 server.py [--port 8420]
浏览器打开 http://127.0.0.1:8420

粘贴任意平台链接自动识别:视频号 / 抖音 / 快手 / 头条 / B站。
平台逻辑位于 platforms/ 模块,本文件只负责 HTTP 层与分发。

API:
  POST /api/parse   {"url", "p"?, "cookie"?, "sessdata"?} → 解析结果
  GET  /api/download?platform=&params=<json>&mode=relay|redirect
  GET  /api/config  → 服务端凭证配置状态

凭证(config.json 或环境变量,前端传入优先):
  yuanbao_cookie / YUANBAO_COOKIE   视频号元宝 Cookie
  sessdata      / BILI_SESSDATA     B站 SESSDATA(解锁 1080P+)
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import platforms  # noqa: E402
from platforms.common import UA_DESKTOP  # noqa: E402

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
CONFIG_FILE = os.path.join(BASE_DIR, "config.json")

_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
}


def load_config():
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            cfg = json.load(f)
            return cfg if isinstance(cfg, dict) else {}
    except (OSError, ValueError):
        return {}


def server_credential(kind):
    """kind: yuanbao | sessdata。环境变量优先于 config.json。"""
    cfg = load_config()
    if kind == "yuanbao":
        return (os.environ.get("YUANBAO_COOKIE", "").strip()
                or str(cfg.get("yuanbao_cookie", "") or "").strip())
    if kind == "sessdata":
        return (os.environ.get("BILI_SESSDATA", "").strip()
                or str(cfg.get("sessdata", "") or "").strip())
    return ""


class Handler(BaseHTTPRequestHandler):
    server_version = "Haokan/1.0"

    def log_message(self, fmt, *args):
        sys.stderr.write("[%s] %s\n" % (self.log_date_time_string(), fmt % args))

    # ---------- 工具 ----------

    def send_json(self, obj, status=200):
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(raw)

    def read_json_body(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0 or length > 1024 * 1024:
            return {}
        try:
            obj = json.loads(self.rfile.read(length).decode("utf-8"))
            return obj if isinstance(obj, dict) else {}
        except (ValueError, UnicodeDecodeError):
            return {}

    def serve_static(self, rel):
        rel = urllib.parse.unquote(rel)
        full = os.path.normpath(os.path.join(STATIC_DIR, rel))
        if not full.startswith(STATIC_DIR) or not os.path.isfile(full):
            self.send_json({"error": "not found"}, 404)
            return
        ext = os.path.splitext(full)[1].lower()
        ctype = _CONTENT_TYPES.get(ext, "application/octet-stream")
        try:
            with open(full, "rb") as f:
                raw = f.read()
        except OSError:
            self.send_json({"error": "read error"}, 500)
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    # ---------- 路由 ----------

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query)
        path = parsed.path
        if path in ("/", "/index.html"):
            self.serve_static("index.html")
        elif path == "/api/config":
            self.send_json({
                "weixinCookie": bool(server_credential("yuanbao")),
                "bilibiliSessdata": bool(server_credential("sessdata")),
            })
        elif path == "/api/download":
            self.handle_download(qs)
        else:
            self.serve_static(path.lstrip("/"))

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path != "/api/parse":
            self.send_json({"error": "未知路径"}, 404)
            return
        body = self.read_json_body()
        text = str(body.get("url") or "").strip()
        if not text:
            self.send_json({"error": "请输入链接或分享口令"}, 400)
            return
        mod = platforms.detect(text)
        if mod is None:
            self.send_json(
                {"error": "未识别的链接平台,支持:视频号 / 抖音 / 快手 / 头条 / B站"}, 422)
            return
        opts = {
            "cookie": str(body.get("cookie") or ""),
            "sessdata": str(body.get("sessdata") or ""),
            "p": body.get("p"),
            "server_cookie": server_credential("yuanbao"),
            "server_sessdata": server_credential("sessdata"),
        }
        try:
            result = mod.parse(text, opts)
        except ValueError as e:
            self.send_json({"error": str(e)}, 422)
            return
        except Exception as e:  # noqa: BLE001
            self.send_json({"error": "解析出错:%s" % e}, 500)
            return
        result.setdefault("platform", mod.KEY)
        result.setdefault("platformName", mod.NAME)
        self.send_json(result)

    # ---------- 下载 ----------

    def resolve_final_url(self, url, headers):
        """服务端解析重定向链至最终地址(浏览器 CORS 无法通过无 ACAO 的中间 302)。"""

        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, newheaders, newurl):
                return None

        opener = urllib.request.build_opener(NoRedirect)
        cur = url
        try:
            for _ in range(5):
                req = urllib.request.Request(cur, headers=dict(headers or {}))
                req.add_header("User-Agent", UA_DESKTOP)
                try:
                    with opener.open(req, timeout=20) as r:
                        r.read(0)
                        return cur
                except urllib.error.HTTPError as e:
                    loc = e.headers.get("Location")
                    if not loc:
                        return cur
                    cur = urllib.parse.urljoin(cur, loc)
                except (urllib.error.URLError, OSError):
                    return cur
        except Exception:  # noqa: BLE001
            pass
        return cur

    def handle_download(self, qs):
        key = (qs.get("platform") or [""])[0]
        mod = platforms.get(key)
        if mod is None:
            self.send_json({"error": "未知平台:%s" % key}, 400)
            return
        try:
            params = json.loads((qs.get("params") or ["{}"])[0])
        except ValueError:
            params = {}
        if not isinstance(params, dict):
            params = {}
        mode = (qs.get("mode") or ["relay"])[0]
        # 前端传入的 SESSDATA 覆盖(仅 B站使用)
        sess = (qs.get("sessdata") or [""])[0].strip() or server_credential("sessdata")
        if sess and not params.get("sessdata"):
            params["sessdata"] = sess

        try:
            urls = mod.relay_urls(params)
        except ValueError as e:
            self.send_json({"error": str(e)}, 422)
            return
        except Exception as e:  # noqa: BLE001
            self.send_json({"error": "下载准备失败:%s" % e}, 500)
            return
        if not urls:
            self.send_json({"error": "未获取到下载地址"}, 422)
            return

        try:
            name = mod.filename(params)
        except Exception:  # noqa: BLE001
            name = "%s_video" % key
        filename = name + ".mp4"
        headers = {}
        try:
            headers = mod.relay_headers(params) or {}
        except Exception:  # noqa: BLE001
            headers = {}

        # 302 直连(仅单段;多段自动转中转拼接)。
        # 中间跳 302 常不带 ACAO,浏览器 fetch 会在跳转处被 CORS 拦截,
        # 故服务端先解析到最终 CDN 地址,让浏览器只面对单跳。
        if mode == "redirect" and len(urls) == 1:
            target = self.resolve_final_url(urls[0], headers)
            self.send_response(302)
            self.send_header("Location", target)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        # 中转:按序流式拼接所有分段;首段连接成功后才发响应头,
        # 失败时返回 502 明确报错,避免客户端拿到静默空文件
        sent = False
        try:
            for idx, u in enumerate(urls):
                req = urllib.request.Request(u)
                req.add_header("User-Agent", UA_DESKTOP)
                for k, v in headers.items():
                    req.add_header(k, v)
                upstream = None
                first = b""
                last_err = None
                ok = False
                attempts = 2 if idx == 0 else 1   # 首段瞬态错误重试一次
                for _ in range(attempts):
                    try:
                        up = urllib.request.urlopen(req, timeout=30)
                        head = up.read(64 * 1024)
                        if not head:
                            up.close()
                            raise urllib.error.URLError("空响应")
                        upstream, first, ok = up, head, True
                        break
                    except urllib.error.HTTPError as e:
                        last_err = e              # 确定性错误(签名失效等),重试无意义
                        break
                    except (urllib.error.URLError, OSError) as e:
                        last_err = e
                        time.sleep(0.5)
                if not ok:
                    raise last_err
                if not sent:
                    # 首块数据已就绪才发响应头:杜绝静默空文件;
                    # 上游带 Content-Length 时透传,浏览器可显示进度与速度
                    self.send_response(200)
                    self.send_header("Content-Type", "video/mp4")
                    self.send_header("Accept-Ranges", "bytes")
                    ulen = upstream.headers.get("Content-Length")
                    if ulen and len(urls) == 1:
                        self.send_header("Content-Length", ulen)
                    quoted = urllib.parse.quote(filename.encode("utf-8"))
                    self.send_header("Content-Disposition",
                                     "attachment; filename*=UTF-8''%s" % quoted)
                    self.end_headers()
                    sent = True
                with upstream:
                    self.wfile.write(first)
                    while True:
                        chunk = upstream.read(64 * 1024)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass  # 用户取消下载
        except urllib.error.HTTPError as e:
            self.log_message("上游下载错误: %s", e.code)
            if not sent:
                self.send_json({"error": "下载链接已失效(%s),重新解析后再试" % e.code}, 502)
        except (urllib.error.URLError, OSError) as e:
            self.log_message("上游下载异常: %s", e)
            if not sent:
                self.send_json({"error": "上游连接失败,请重试:%s" % e}, 502)


def main():
    ap = argparse.ArgumentParser(description="视频下载统一入口")
    ap.add_argument("--port", type=int,
                    default=int(os.environ.get("PORT", 8420)),
                    help="监听端口(默认 8420)")
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()

    try:
        httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    except OSError as e:
        sys.exit("端口 %d 启动失败:%s" % (args.port, e))

    print("视频下载已启动: http://%s:%d" % (args.host, args.port))
    print("平台:%s" % " / ".join(m.NAME for m in platforms.PLATFORMS))
    print("服务端凭证: 视频号元宝 %s · B站 SESSDATA %s" % (
        "已配置" if server_credential("yuanbao") else "未配置",
        "已配置" if server_credential("sessdata") else "未配置"))
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
        httpd.server_close()


if __name__ == "__main__":
    main()