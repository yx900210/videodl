#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""微信视频号平台模块。

链接形态:weixin.qq.com/sph/<id> 或 channels.weixin.qq.com/finder-preview/...
解析链路:短链 → finder-preview 匿名元数据 → 元宝接口换临时凭证 → 完整作品信息。
元宝 Cookie:opts["cookie"](前端传入)优先,其次 opts["server_cookie"](服务端配置)。
"""

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from .common import UA_DESKTOP, TIMEOUT, http_get, sanitize_filename

KEY = "weixin"
NAME = "视频号"

FEED_INFO_API = "https://channels.weixin.qq.com/finder-preview/api/feed/get_feed_info"
SPH_PAGE = "https://channels.weixin.qq.com/finder-preview/pages/sph"
FEED_PAGE = "https://channels.weixin.qq.com/finder-preview/pages/feed"
YUANBAO_API = "https://yuanbao.tencent.com/api/weixin/get_parse_result"

_DETECT_RE = re.compile(
    r"weixin\.qq\.com/sph/|channels\.weixin\.qq\.com/finder-preview|"
    r"finder-preview/pages/sph\?id=")


def detect(text):
    return bool(_DETECT_RE.search(text or ""))


def _short_uri(url):
    m = re.search(r"(?:^|/)sph/([A-Za-z0-9]+)", urllib.parse.urlparse(url).path)
    if m:
        return m.group(1)
    try:
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        if qs.get("id"):
            return qs["id"][0]
    except ValueError:
        pass
    try:
        resp, final = http_get(url, timeout=15, ua=UA_DESKTOP)
        resp.close()
        m = re.search(r"(?:^|/)sph/([A-Za-z0-9]+)", urllib.parse.urlparse(final).path)
        if m:
            return m.group(1)
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(final).query)
        if qs.get("id"):
            return qs["id"][0]
    except (urllib.error.URLError, ValueError, OSError):
        pass
    return None


def _feed_info(payload, referer, page_url):
    """调用 get_feed_info(POST),带网关重试(偶发 401/5xx)。"""
    rid = "%08x" % (int.from_bytes(os.urandom(4), "big") & 0xFFFFFFFF)
    url = "%s?_rid=%s&_pageUrl=%s" % (
        FEED_INFO_API, rid, urllib.parse.quote(page_url, safe=""))
    headers = {
        "Origin": "https://channels.weixin.qq.com",
        "Referer": referer,
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }
    data = json.dumps(payload).encode("utf-8")
    last = (0, {})
    for attempt in range(3):
        req = urllib.request.Request(url, data=data, method="POST")
        req.add_header("Content-Type", "application/json")
        req.add_header("Accept", "application/json, text/plain, */*")
        req.add_header("User-Agent", UA_DESKTOP)
        for k, v in headers.items():
            req.add_header(k, v)
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                status = r.status
                body = json.loads(r.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            status = e.code
            try:
                body = json.loads(e.read().decode("utf-8", "replace"))
            except ValueError:
                body = {"_raw": ""}
        except (urllib.error.URLError, OSError, ValueError):
            status, body = 0, {}
        last = (status, body)
        if status and status < 500 and status != 401:
            return last
        time.sleep(0.5)
    return last


def parse(text, opts=None):
    opts = opts or {}
    short = _short_uri(text.strip())
    if not short:
        raise ValueError("无法识别链接,请粘贴视频号分享链接(形如 https://weixin.qq.com/sph/xxxx)")

    # 第一步:匿名元数据
    status, body = _feed_info(
        {"baseReq": {"generalToken": ""}, "shortUri": short},
        referer="%s?id=%s" % (SPH_PAGE, urllib.parse.quote(short, safe="")),
        page_url=SPH_PAGE)
    if status == 401:
        raise ValueError("微信接口鉴权失败,请稍后重试")
    data = (body.get("data") or {}) if isinstance(body, dict) else {}
    feed = data.get("feedInfo") or {}
    author = data.get("authorInfo") or {}
    err_msg = data.get("errMsg") or {}
    if not feed and isinstance(err_msg, dict) and err_msg.get("type"):
        raise ValueError(err_msg.get("title") or "内容不存在或暂时无法播放")
    if not feed:
        raise ValueError("未找到该链接对应的作品")

    nickname = author.get("nickname") or ""
    description = feed.get("description") or ""
    cover = feed.get("coverUrl") or ""
    result = {
        "platform": KEY, "platformName": NAME,
        "title": description, "author": nickname,
        "cover": cover, "durationMs": 0,
        "stats": [s for s in [
            ("点赞 " + feed["likeCountFmt"]) if feed.get("likeCountFmt") else "",
            ("转发 " + feed["forwardCountFmt"]) if feed.get("forwardCountFmt") else "",
        ] if s],
    }

    # 第二步:元宝换凭证
    cookie = (opts.get("cookie") or "").strip() or (opts.get("server_cookie") or "").strip()
    if not cookie:
        result.update({"isVideo": False,
                       "reason": "需配置元宝 Cookie 才能获取视频(设置面板中粘贴)",
                       "downloadParams": None})
        return result
    try:
        payload = json.dumps({"type": "video_channel_url", "url": text.strip(), "scene": 1}).encode()
        req = urllib.request.Request(YUANBAO_API, data=payload, method="POST")
        req.add_header("Content-Type", "application/json")
        req.add_header("Accept", "application/json, text/plain, */*")
        req.add_header("Origin", "https://yuanbao.tencent.com")
        req.add_header("Referer", "https://yuanbao.tencent.com/chat")
        req.add_header("x-source", "web")
        req.add_header("User-Agent", UA_DESKTOP)
        req.add_header("Cookie", cookie)
        with urllib.request.urlopen(req, timeout=20) as r:
            yb = json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise ValueError("元宝 Cookie 无效或已过期,请重新粘贴(需含 hy_user 与 hy_token)")
        raise ValueError("元宝接口请求失败:%s" % e.code)
    playable = ((yb.get("data") or {}).get("playable_url")) or ""
    if not playable:
        raise ValueError("元宝未返回可播放地址,请稍后重试")
    q = urllib.parse.parse_qs(urllib.parse.urlparse(playable).query)
    token = (q.get("token") or [""])[0]
    eid = (q.get("eid") or [""])[0]
    if not token or not eid:
        raise ValueError("元宝响应缺少临时凭证(token/eid)")

    # 第三步:带凭证取完整信息
    feed_referer = "%s?%s" % (FEED_PAGE, urllib.parse.urlencode({
        "entry_card_type": 48, "comment_scene": 39, "appid": 0,
        "token": token, "entry_scene": 0, "eid": eid}))
    status, body = _feed_info(
        {"baseReq": {"generalToken": token}, "exportId": eid},
        referer=feed_referer, page_url=FEED_PAGE)
    data = (body.get("data") or {}) if isinstance(body, dict) else {}
    feed = data.get("feedInfo") or {}
    author = data.get("authorInfo") or author
    video_url = (feed.get("videoUrl")
                 or (feed.get("h264VideoInfo") or {}).get("videoUrl")
                 or (feed.get("h265VideoInfo") or {}).get("videoUrl"))
    if not video_url:
        if feed.get("picInfo"):
            raise ValueError("该作品是图集,暂不支持下载")
        raise ValueError("接口未返回视频直链(可能是直播回放或受限内容)")

    result.update({
        "isVideo": True,
        "title": feed.get("description") or description,
        "author": author.get("nickname") or nickname,
        "cover": feed.get("coverUrl") or cover,
        "videoUrl": video_url,
        "downloadParams": {"url": video_url, "title": result["title"]},
    })
    return result


def relay_urls(params):
    return [params["url"]]


def relay_headers(params):
    return {}


def filename(params):
    return sanitize_filename(params.get("title"), "视频号视频")