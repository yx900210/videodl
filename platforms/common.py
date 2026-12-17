#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""平台公共工具:HTTP 请求与文件名清洗。"""

import re
import time
import urllib.error
import urllib.request

UA_DESKTOP = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
              "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36")
UA_MOBILE = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
             "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 "
             "Mobile/15E148 Safari/604.1")

TIMEOUT = 15

# 限流/瞬态错误:B站 412、通用 429/5xx
RETRY_CODES = (412, 429, 500, 502, 503, 504)


def http_get(url, headers=None, timeout=TIMEOUT, ua=UA_DESKTOP, retries=2):
    """发起 GET,自动跟随重定向,返回 (响应对象, 最终 URL)。

    412/429/5xx 等瞬态状态码退避重试(默认 2 次),避免 B站式限流直接报错。
    """
    h = {"User-Agent": ua}
    if headers:
        h.update(headers)
    last = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, headers=h)
        try:
            resp = urllib.request.urlopen(req, timeout=timeout)
            return resp, resp.geturl()
        except urllib.error.HTTPError as e:
            if e.code in RETRY_CODES and attempt < retries:
                last = e
                e.close()
                time.sleep(0.8 * (attempt + 1))
                continue
            raise
    raise last


def http_get_json(url, headers=None, timeout=TIMEOUT, ua=UA_DESKTOP):
    """GET 并解析 JSON。"""
    resp, _ = http_get(url, headers=headers, timeout=timeout, ua=ua)
    try:
        import json
        return json.loads(resp.read().decode("utf-8", "replace"))
    finally:
        resp.close()


def sanitize_filename(title, fallback, maxlen=80):
    """清洗标题为安全文件名(不含扩展名)。"""
    name = re.sub(r'[\\/:*?"<>|\r\n\t\x00-\x1f]', " ", title or "").strip()
    name = re.sub(r"\s+", " ", name)
    if not name:
        name = fallback
    return name[:maxlen]