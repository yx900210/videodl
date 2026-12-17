#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""快手平台模块。

链接形态:v.kuaishou.com/<code> 短链。
解析链路:短链 → chenzhongtech 作品页 → window.INIT_STATE(键名混淆、值明文)
→ photo 对象(mainMvUrls 视频直链,双 CDN 镜像,无需登录)。
"""

import json
import re
import urllib.error
import urllib.parse

from .common import UA_MOBILE, TIMEOUT, http_get, sanitize_filename

KEY = "kuaishou"
NAME = "快手"

SHORT_LINK_RE = re.compile(r"https?://v\.kuaishou\.com/[A-Za-z0-9_\-]+/?")
PHOTO_PAGE_RE = re.compile(r"chenzhongtech\.com/fw/photo/([A-Za-z0-9_\-]+)")
INIT_STATE_RE = re.compile(
    r"window\.INIT_STATE\s*=\s*(\{.*?\})\s*;?\s*</script>", re.S)

_DETECT_RE = re.compile(r"v\.kuaishou\.com/|chenzhongtech\.com/fw/photo/")


def detect(text):
    return bool(_DETECT_RE.search(text or ""))


def _extract_page_url(text):
    m = SHORT_LINK_RE.search(text)
    if m:
        resp, final_url = http_get(m.group(0), timeout=TIMEOUT, ua=UA_MOBILE)
        resp.close()
        if PHOTO_PAGE_RE.search(final_url):
            return final_url.split("?")[0]
        if "toutiao" not in final_url and "kuaishou" in final_url:
            raise ValueError("该链接不是视频作品(可能是图文文章),暂不支持")
        raise ValueError("短链跳转后未找到作品页,请确认链接有效")
    m = PHOTO_PAGE_RE.search(text)
    if m:
        return "https://v.m.chenzhongtech.com/fw/photo/%s/" % m.group(1)
    raise ValueError("未找到快手链接,请粘贴 v.kuaishou.com 短链或完整分享口令")


def _find_photo(data):
    def walk(o):
        if isinstance(o, dict):
            if "photoType" in o and ("mainMvUrls" in o or "caption" in o):
                return o
            for v in o.values():
                r = walk(v)
                if r is not None:
                    return r
        elif isinstance(o, list):
            for v in o:
                r = walk(v)
                if r is not None:
                    return r
        return None
    return walk(data)


def parse(text, opts=None):
    page_url = _extract_page_url(text.strip())
    try:
        resp, _ = http_get(page_url, timeout=TIMEOUT, ua=UA_MOBILE)
        html = resp.read().decode("utf-8", "replace")
        resp.close()
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise ValueError("作品页请求失败:%s" % e)

    photo = None
    for m in INIT_STATE_RE.finditer(html):
        try:
            data = json.loads(m.group(1))
        except json.JSONDecodeError:
            continue
        photo = _find_photo(data)
        if photo is not None:
            break
    if photo is None:
        raise ValueError("快手页面结构可能有变化(未找到 INIT_STATE 作品数据),请稍后重试")

    photo_type = photo.get("photoType") or ""
    caption = photo.get("caption") or ""
    author = photo.get("userName") or ""
    base = {"platform": KEY, "platformName": NAME,
            "title": caption, "author": author}
    if photo_type != "VIDEO":
        if photo_type in ("IMAGE", "PHOTO", "PIC"):
            reason = "该作品是图文,暂不支持下载"
        elif "LIVE" in photo_type:
            reason = "该作品是直播回放,暂不支持下载"
        else:
            reason = "暂不支持该作品类型(%s)" % (photo_type or "未知")
        base.update({"isVideo": False, "reason": reason,
                     "cover": "", "durationMs": 0, "stats": [],
                     "downloadParams": None})
        return base

    mv_urls = photo.get("mainMvUrls") or []
    urls = [u.get("url") for u in mv_urls if isinstance(u, dict) and u.get("url")]
    if not urls:
        base.update({"isVideo": False,
                     "reason": "未找到视频直链(可能已被删除或仅支持 App 内观看)",
                     "cover": "", "durationMs": 0, "stats": [],
                     "downloadParams": None})
        return base

    cover = ""
    for c in photo.get("coverUrls") or []:
        if isinstance(c, dict) and c.get("url"):
            cover = c["url"]
            break

    stats = []
    if photo.get("viewCount"):
        stats.append("播放 %s" % _fmt_count(photo["viewCount"]))
    if photo.get("likeCount"):
        stats.append("点赞 %s" % _fmt_count(photo["likeCount"]))

    base.update({
        "isVideo": True,
        "cover": cover,
        # photo.duration 单位为毫秒(勿再 ×1000)
        "durationMs": photo.get("duration") or 0,
        "stats": stats,
        "videoUrl": urls[0],
        "downloadParams": {"url": urls[0], "title": caption,
                           "id": str(photo.get("photoId") or "")},
    })
    return base


def _fmt_count(n):
    try:
        n = int(n)
    except (TypeError, ValueError):
        return str(n)
    if n >= 100000000:
        return ("%.1f" % (n / 100000000)).rstrip("0").rstrip(".") + "亿"
    if n >= 10000:
        return ("%.1f" % (n / 10000)).rstrip("0").rstrip(".") + "万"
    return str(n)


def relay_urls(params):
    return [params["url"]]


def relay_headers(params):
    return {}


def filename(params):
    return sanitize_filename(params.get("title"), "kuaishou_%s" % params.get("id", ""))