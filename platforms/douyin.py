#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""抖音平台模块。

链接形态:v.douyin.com/<code> 短链或 douyin.com/video/<id>。
解析链路:短链 → iesdouyin 分享页 → _ROUTER_DATA → 播放地址。
"""

import json
import re
import urllib.error
import urllib.parse

from .common import UA_MOBILE, TIMEOUT, http_get, sanitize_filename

KEY = "douyin"
NAME = "抖音"

SHORT_LINK_RE = re.compile(r"https?://v\.douyin\.com/[A-Za-z0-9_\-]+/?")
DIRECT_ID_RE = re.compile(r"(?:www\.douyin\.com/video/|iesdouyin\.com/share/video/)(\d+)")
ROUTER_DATA_RE = re.compile(r"window\._ROUTER_DATA\s*=\s*(\{.*?\})\s*</script>", re.S)

_DETECT_RE = re.compile(r"v\.douyin\.com/|douyin\.com/video/|iesdouyin\.com/share/video/")


def detect(text):
    return bool(_DETECT_RE.search(text or ""))


def _extract_video_id(text):
    m = SHORT_LINK_RE.search(text)
    if m:
        resp, final_url = http_get(m.group(0), timeout=TIMEOUT, ua=UA_MOBILE)
        resp.close()
        # 短链跳转目标有两种形态:/share/video/<id>/ 与 /share/forward/<id>/
        m2 = re.search(r"/share/(?:video|forward)/(\d+)", final_url)
        if not m2:
            m2 = re.search(r"[?&](?:modal_id|aweme_id)=(\d+)", final_url)
        if not m2:
            raise ValueError("短链跳转后未找到视频 ID,请确认链接有效")
        return m2.group(1)
    m = DIRECT_ID_RE.search(text)
    if m:
        return m.group(1)
    raise ValueError("未找到抖音链接,请粘贴 v.douyin.com 短链或完整分享口令")


def parse(text, opts=None):
    aweme_id = _extract_video_id(text.strip())
    url = "https://www.iesdouyin.com/share/video/%s/" % aweme_id
    try:
        resp, _ = http_get(url, timeout=TIMEOUT, ua=UA_MOBILE)
        html = resp.read().decode("utf-8", "replace")
        resp.close()
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise ValueError("分享页请求失败:%s" % e)

    m = ROUTER_DATA_RE.search(html)
    if not m:
        raise ValueError("抖音页面结构可能有变化(未找到 _ROUTER_DATA),请稍后重试")
    try:
        data = json.loads(m.group(1))
    except json.JSONDecodeError:
        raise ValueError("抖音页面数据解析失败,请稍后重试")
    try:
        page = data["loaderData"]["video_(id)/page"]
        item = page["videoInfoRes"]["item_list"][0]
    except (KeyError, IndexError, TypeError):
        raise ValueError("未找到视频数据,可能链接已失效或需要登录")

    video = item.get("video") or {}
    play_addr = video.get("play_addr") or {}
    uri = play_addr.get("uri")
    desc = item.get("desc") or ""
    author = (item.get("author") or {}).get("nickname") or ""
    if not uri:
        if item.get("images"):
            reason = "该作品是图文,暂不支持下载"
        else:
            reason = "视频数据为空(可能是较早的视频或已被删除)"
        return {"platform": KEY, "platformName": NAME, "isVideo": False,
                "reason": reason, "title": desc, "author": author,
                "cover": "", "durationMs": 0, "stats": [], "downloadParams": None}

    cover_list = (video.get("cover") or {}).get("url_list") or []
    cover = cover_list[0] if cover_list else ""
    play_url = ("https://aweme.snssdk.com/aweme/v1/play/"
                "?line=0&ratio=720p&video_id=%s" % urllib.parse.quote(uri))
    return {
        "platform": KEY, "platformName": NAME, "isVideo": True,
        "title": desc, "author": author,
        "cover": cover,
        "durationMs": video.get("duration") or 0,
        "stats": [],
        "videoUrl": play_url,
        "downloadParams": {"url": play_url, "title": desc, "id": uri},
    }


def relay_urls(params):
    return [params["url"]]


def relay_headers(params):
    return {}


def filename(params):
    return sanitize_filename(params.get("title"), "douyin_%s" % params.get("id", ""))