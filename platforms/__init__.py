#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""平台注册表:按链接特征自动识别平台。

每个平台模块需提供:
  KEY / NAME          平台标识与显示名
  detect(text)->bool  链接是否属于该平台
  parse(text, opts)->dict  解析结果(统一字段 + 平台特有字段)
  relay_urls(params)->[url]  下载上游地址(列表;多项为分段,按序拼接)
  filename(params)->str      建议文件名(不含扩展名)
  relay_headers(params)->dict 可选,中转下载附加请求头
"""

from . import bilibili, douyin, kuaishou, toutiao, weixin

PLATFORMS = [weixin, douyin, kuaishou, toutiao, bilibili]

_BY_KEY = {m.KEY: m for m in PLATFORMS}


def detect(text):
    """返回匹配的平台模块;无匹配返回 None。"""
    for mod in PLATFORMS:
        try:
            if mod.detect(text):
                return mod
        except Exception:
            continue
    return None


def get(key):
    return _BY_KEY.get(key)