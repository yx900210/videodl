#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""今日头条平台模块。

链接形态:m.toutiao.com/is/<code> 短链或 toutiao.com/video/<id>。
解析链路:作品页 → RENDER_DATA(URL 编码 JSON)→ articleInfo →
playAuthTokenV2(base64 预签名 VOD 凭证)→ GetPlayInfo → 逐条测速选最快 MP4 直链。
"""

import base64
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from .common import UA_MOBILE, TIMEOUT, http_get, sanitize_filename

KEY = "toutiao"
NAME = "头条"

SHORT_LINK_RE = re.compile(r"https?://m\.toutiao\.com/is/[A-Za-z0-9]+/?")
VIDEO_PAGE_RE = re.compile(r"(?:m\.|www\.)toutiao\.com/video/(\d+)")
RENDER_DATA_RE = re.compile(
    r'<script id="RENDER_DATA" type="application/json">([\s\S]*?)</script>')

VOD_API = "https://vod.bytedanceapi.com/"
QN_REQUEST = 116

_DETECT_RE = re.compile(r"m\.toutiao\.com/is/|(?:m\.|www\.)toutiao\.com/video/")


def detect(text):
    return bool(_DETECT_RE.search(text or ""))


def _extract_page_url(text):
    m = SHORT_LINK_RE.search(text)
    if m:
        resp, final_url = http_get(m.group(0), timeout=TIMEOUT, ua=UA_MOBILE)
        resp.close()
        if VIDEO_PAGE_RE.search(final_url):
            return final_url.split("?")[0]
        if "toutiao.com" in final_url:
            raise ValueError("该链接不是视频作品(可能是图文文章),暂不支持")
        raise ValueError("短链跳转后未找到视频页,请确认链接有效")
    m = VIDEO_PAGE_RE.search(text)
    if m:
        return "https://m.toutiao.com/video/%s/" % m.group(1)
    raise ValueError("未找到头条链接,请粘贴 m.toutiao.com/is/… 短链或完整分享口令")


def _get_play_info(play_auth_token):
    tok = play_auth_token.strip()
    tok += "=" * (-len(tok) % 4)
    try:
        decoded = base64.urlsafe_b64decode(tok).decode("utf-8", "replace")
        token = json.loads(decoded)["GetPlayInfoToken"]
    except (ValueError, KeyError, TypeError) as e:
        raise ValueError("播放凭证解析失败:%s" % e)
    resp, _ = http_get(VOD_API + "?" + token, timeout=TIMEOUT, ua=UA_MOBILE)
    try:
        data = json.loads(resp.read().decode("utf-8", "replace"))
    finally:
        resp.close()
    play_list = ((data.get("Result") or {}).get("Data") or {}).get("PlayInfoList") or []
    if not play_list:
        raise ValueError("VOD 未返回播放地址(视频可能仅支持 App 内观看)")
    return play_list


def _probe_speed(url, window=0.5, cap=1048576):
    """快速测速:限时 window 秒读取至多 cap 字节,返回 MB/s(失败 0)。"""
    req = urllib.request.Request(
        url, headers={"User-Agent": UA_MOBILE, "Range": "bytes=0-%d" % (cap - 1)})
    t0 = time.time()
    n = 0
    try:
        with urllib.request.urlopen(req, timeout=window + 2.0) as r:
            while n < cap and time.time() - t0 < window:
                b = r.read(131072)
                if not b:
                    break
                n += len(b)
    except Exception:  # noqa: BLE001
        return 0.0
    return (n / max(time.time() - t0, 0.05)) / 1048576


def pick_fastest(play_list):
    """VOD 各直链分片冷热随机(同视频不同清晰度速度可差 20 倍),
    纯按码率选会押中冷分片;逐个快速测速后选最快者。"""
    cands = [p for p in play_list if p.get("MainPlayUrl")]
    if not cands:
        return max(play_list, key=lambda p: (p.get("Height") or 0, p.get("Bitrate") or 0))
    scored = [(p, _probe_speed(p["MainPlayUrl"])) for p in cands]
    return max(scored, key=lambda t: (t[1], t[0].get("Height") or 0,
                                      t[0].get("Bitrate") or 0))[0]


def parse(text, opts=None):
    page_url = _extract_page_url(text.strip())
    try:
        resp, _ = http_get(page_url, timeout=TIMEOUT, ua=UA_MOBILE)
        html = resp.read().decode("utf-8", "replace")
        resp.close()
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise ValueError("视频页请求失败:%s" % e)

    m = RENDER_DATA_RE.search(html)
    ai = None
    if m:
        try:
            data = json.loads(urllib.parse.unquote(m.group(1)))
            ai = data.get("articleInfo") if isinstance(data.get("articleInfo"), dict) else None
        except (json.JSONDecodeError, ValueError):
            ai = None
    if ai is None:
        raise ValueError("头条页面结构可能有变化(未找到 RENDER_DATA),请稍后重试")

    title = ai.get("title") or ""
    media_user = ai.get("mediaUser") or {}
    author = media_user.get("screenName") or ""
    avatar = media_user.get("avatarUrl") or ""
    cover = ai.get("posterUrl") or ""
    base = {"platform": KEY, "platformName": NAME,
            "title": title, "author": author, "cover": cover}

    video_id = ai.get("videoId") or ""
    if not video_id:
        base.update({"isVideo": False,
                     "reason": "该作品不是小视频(可能是图文文章),暂不支持",
                     "durationMs": 0, "stats": [], "downloadParams": None})
        return base
    play_auth = ai.get("playAuthTokenV2") or ""
    if not play_auth:
        base.update({"isVideo": False,
                     "reason": "未找到播放凭证,视频可能受限",
                     "durationMs": 0, "stats": [], "downloadParams": None})
        return base

    play_list = _get_play_info(play_auth)
    best = pick_fastest(play_list)
    main_url = best.get("MainPlayUrl") or ""
    if not main_url:
        raise ValueError("播放信息中无直链(MainPlayUrl 为空)")

    duration = ai.get("videoDuration") or 0
    stats = []
    if ai.get("videoPlayCount"):
        n = ai["videoPlayCount"]
        stats.append("播放 " + (_fmt_count(n) if isinstance(n, int) else str(n)))
    base.update({
        "isVideo": True,
        "durationMs": int(duration) * 1000 if duration else 0,
        "stats": stats,
        "videoUrl": main_url,
        "definition": best.get("Definition") or "",
        "downloadParams": {"url": main_url, "title": title, "id": video_id},
    })
    return base


def _fmt_count(n):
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
    return sanitize_filename(params.get("title"), "toutiao_%s" % params.get("id", ""))