#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""平台公共工具:HTTP 请求与文件名清洗。"""

import re
import urllib.error
import urllib.request

UA_DESKTOP = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
              "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36")
UA_MOBILE = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
             "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 "
             "Mobile/15E148 Safari/604.1")

TIMEOUT = 15


def http_get(url, headers=None, timeout=TIMEOUT, ua=UA_DESKTOP):
    """发起 GET,自动跟随重定向,返回 (响应对象, 最终 URL)。"""
    h = {"User-Agent": ua}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h)
    resp = urllib.request.urlopen(req, timeout=timeout)
    return resp, resp.geturl()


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