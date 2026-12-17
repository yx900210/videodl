# 好看 · 多平台视频下载

粘贴任意平台链接或分享口令,**自动识别平台**并解析下载:
视频号 / 抖音 / 快手 / 头条 / B站。

纯 Python 标准库实现,零依赖。

## 快速开始

```bash
cd 视频解析
python3 server.py            # 默认端口 8420
```

打开 <http://127.0.0.1:8420>。

## 目录结构

```
server.py              # 统一 HTTP 入口:静态服务 + /api/parse + /api/download 分发
static/index.html      # 统一前端(自动识别平台、设置面板、B站清晰度/分P)
platforms/
  __init__.py          # 平台注册表与链接特征识别
  common.py            # 公共工具(HTTP、文件名清洗)
  weixin.py            # 视频号:finder-preview + 元宝换凭证
  douyin.py            # 抖音:iesdouyin 分享页 _ROUTER_DATA
  kuaishou.py          # 快手:INIT_STATE(键混淆、值明文)
  toutiao.py           # 头条:RENDER_DATA + 预签名 VOD 凭证
  bilibili.py          # B站:view/playurl API,html5 混流 MP4,分P/多清晰度
```

新增平台:在 `platforms/` 写一个模块(实现 `detect/parse/relay_urls/filename`,
见 `__init__.py` 头部约定),注册进 `PLATFORMS` 即可,前端零改动。

## 平台凭证(可选)

| 平台 | 凭证 | 作用 | 配置方式 |
|---|---|---|---|
| 视频号 | 元宝 Cookie(hy_user/hy_token) | 获取视频直链(必需) | 网页设置面板 / `config.json` 的 `yuanbao_cookie` / 环境变量 `YUANBAO_COOKIE` |
| B站 | SESSDATA | 解锁 1080P+(匿名最高 720P) | 网页设置面板 / `config.json` 的 `sessdata` / 环境变量 `BILI_SESSDATA` |

网页设置面板中粘贴的值存于浏览器 localStorage,优先于服务端配置。

## API

| 端点 | 说明 |
|---|---|
| `POST /api/parse` | `{"url", "p"?, "cookie"?, "sessdata"?}` → 解析结果(含 `platform`、`downloadParams`) |
| `GET /api/download` | `?platform=&params=<json>&mode=relay\|redirect&sessdata=` → 下载 |
| `GET /api/config` | 服务端凭证配置状态 |

`mode=relay` 服务器中转(多分段自动拼接);`mode=redirect` 302 直连 CDN。

## 常见问题

- 视频号提示需配置 Cookie:登录 [元宝网页版](https://yuanbao.tencent.com),
  F12 → Cookies 复制 `hy_user`/`hy_token`,粘贴进设置面板。
- B站提示 720P 上限:配置 SESSDATA 解锁 1080P+。
- 直链有时效(数小时至数天),过期重新解析即可。
- 头条/快手/抖音的页面结构若被平台调整,对应模块需重新逆向。