#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""哔哩哔哩平台模块。

链接形态:b23.tv/<code> 短链或 bilibili.com/video/BVxxxx(/avxxxx)。
解析链路:view API(元数据+分P)→ playurl API(html5 MP4 模式,混流直链)。
匿名最高 720P;opts["sessdata"](SESSDATA)可解锁 1080P+。
超长视频可能返回多个 durl 分段,按序拼接即完整视频。
"""

import json
import re
import urllib.error
import urllib.parse
import urllib.request

from .common import UA_DESKTOP, TIMEOUT, http_get, sanitize_filename

KEY = "bilibili"
NAME = "B站"

VIEW_API = "https://api.bilibili.com/x/web-interface/view"
PLAY_API = "https://api.bilibili.com/x/player/playurl"

SHORT_LINK_RE = re.compile(r"https?://b23\.tv/[A-Za-z0-9]+/?")
BV_LINK_RE = re.compile(r"(?:m\.|www\.)?bilibili\.com/video/(BV[0-9A-Za-z]{10})")
AV_LINK_RE = re.compile(r"(?:m\.|www\.)?bilibili\.com/video/av(\d+)")

QN_NAMES = {16: "360P", 32: "480P", 64: "720P", 80: "1080P",
            112: "1080P 高码率", 116: "1080P 60帧", 120: "4K"}
QN_REQUEST = 116

_DETECT_RE = re.compile(r"b23\.tv/|bilibili\.com/video/")


def detect(text):
    return bool(_DETECT_RE.search(text or ""))


def _api_headers(sessdata=""):
    h = {"User-Agent": UA_DESKTOP, "Referer": "https://www.bilibili.com/"}
    if sessdata:
        h["Cookie"] = "SESSDATA=%s" % sessdata
    return h


def _extract_ids(text):
    m = SHORT_LINK_RE.search(text)
    if m:
        resp, final_url = http_get(m.group(0), timeout=TIMEOUT, ua=UA_DESKTOP)
        resp.close()
        m2 = BV_LINK_RE.search(final_url)
        if m2:
            return m2.group(1), None
        m2 = AV_LINK_RE.search(final_url)
        if m2:
            return None, m2.group(1)
        raise ValueError("短链跳转后未找到视频 BV 号,请确认链接有效")
    m = BV_LINK_RE.search(text)
    if m:
        return m.group(1), None
    m = AV_LINK_RE.search(text)
    if m:
        return None, m.group(1)
    raise ValueError("未找到 B 站链接,请粘贴 b23.tv 短链或含 BV 号的链接")


def _api_get_json(url, params, sessdata):
    full = url + "?" + urllib.parse.urlencode(params)
    resp, _ = http_get(full, headers=_api_headers(sessdata),
                       timeout=TIMEOUT, ua=UA_DESKTOP)
    try:
        data = json.loads(resp.read().decode("utf-8", "replace"))
    finally:
        resp.close()
    code = data.get("code")
    if code == -404:
        raise ValueError("视频不存在或已被删除")
    if code != 0:
        raise ValueError("B 站接口返回错误(code=%s):%s" % (code, data.get("message") or ""))
    return data.get("data") or {}


def _get_video_info(bvid, aid, sessdata):
    params = {"bvid": bvid} if bvid else {"aid": aid}
    data = _api_get_json(VIEW_API, params, sessdata)
    pages = data.get("pages") or []
    return {
        "bvid": data.get("bvid") or (bvid or ""),
        "aid": str(data.get("aid") or ""),
        "title": data.get("title") or "",
        "author": (data.get("owner") or {}).get("name") or "",
        "cover": (data.get("pic") or "").replace("http://", "https://"),
        "viewCount": (data.get("stat") or {}).get("view") or 0,
        "likeCount": (data.get("stat") or {}).get("like") or 0,
        "pages": [
            {"page": p.get("page") or (i + 1), "cid": str(p.get("cid") or ""),
             "part": p.get("part") or "", "durationSec": p.get("duration") or 0}
            for i, p in enumerate(pages)
        ],
    }


def _get_segments(bvid, cid, qn, sessdata):
    """playurl(html5 mp4 模式)取混流 MP4 分段,返回 [(url, sizeMB, lengthSec), ...]。"""
    params = {"bvid": bvid, "cid": cid, "qn": qn,
              "fnval": 0, "platform": "html5", "high_quality": 1}
    data = _api_get_json(PLAY_API, params, sessdata)
    durl = data.get("durl") or []
    if not durl:
        raise ValueError("未获取到 MP4 直链(可尝试降低清晰度)")
    segments = sorted(
        ({"order": u.get("order") or (i + 1), "url": u.get("url") or "",
          "size": u.get("size") or 0, "length": u.get("length") or 0}
         for i, u in enumerate(durl)),
        key=lambda s: s["order"])
    return segments, data.get("quality") or qn, data.get("accept_quality") or []


def parse(text, opts=None):
    opts = opts or {}
    sessdata = (opts.get("sessdata") or "").strip() or (opts.get("server_sessdata") or "").strip()
    try:
        page = int(opts.get("p") or 1)
    except (TypeError, ValueError):
        page = 1

    bvid, aid = _extract_ids(text.strip())
    info = _get_video_info(bvid, aid, sessdata)
    pages = info["pages"]
    if not pages:
        raise ValueError("未找到分 P 信息(cid 为空)")
    idx = max(0, min(page - 1, len(pages) - 1))
    sel = pages[idx]
    segments, actual_qn, accept = _get_segments(info["bvid"], sel["cid"], QN_REQUEST, sessdata)

    stats = []
    if info["viewCount"]:
        stats.append("播放 " + _fmt_count(info["viewCount"]))
    if info["likeCount"]:
        stats.append("点赞 " + _fmt_count(info["likeCount"]))

    return {
        "platform": KEY, "platformName": NAME, "isVideo": True,
        "title": info["title"], "author": info["author"],
        "cover": info["cover"],
        "durationMs": sel["durationSec"] * 1000,
        "stats": stats,
        "bvid": info["bvid"],
        "cid": sel["cid"],
        "selectedPage": sel["page"],
        "pageCount": len(pages),
        "pages": pages,
        "quality": actual_qn,
        "qualityName": QN_NAMES.get(actual_qn, str(actual_qn)),
        "qualities": [{"qn": q, "name": QN_NAMES.get(q, str(q))}
                      for q in sorted(accept, reverse=True) if q in QN_NAMES],
        "loggedIn": bool(sessdata),
        "segmentCount": len(segments),
        "segments": [{"order": s["order"],
                      "sizeMB": round(s["size"] / 1048576, 1),
                      "lengthSec": s["length"] // 1000} for s in segments],
        "videoUrl": segments[0]["url"],
        "downloadParams": {
            "bvid": info["bvid"], "cid": sel["cid"],
            "qn": actual_qn, "title": info["title"], "p": sel["page"],
            "pageCount": len(pages),
        },
    }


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
    """下载时重取 playurl(直链可能已过期),返回分段 URL 列表。"""
    sessdata = (params.get("sessdata") or "").strip()
    bvid = params.get("bvid") or ""
    cid = str(params.get("cid") or "")
    qn = int(params.get("qn") or QN_REQUEST)
    if not (bvid and cid):
        raise ValueError("缺少 bvid/cid 参数")
    segments, _, _ = _get_segments(bvid, cid, qn, sessdata)
    return [s["url"] for s in segments]


def relay_headers(params):
    return {}


def filename(params):
    name = sanitize_filename(params.get("title"), "bilibili_%s" % params.get("bvid", ""))
    page = int(params.get("p") or 0)
    page_count = int(params.get("pageCount") or 1)
    if page > 0 and page_count > 1:
        name += "_P%02d" % page
    qn = params.get("qn")
    if qn in QN_NAMES:
        name += "_%s" % QN_NAMES[qn]
    return name