# -*- coding: utf-8 -*-
# 站 [madou] 专属代码（2026-12-08 破解接入）。conf 于文件底部注册进 _common.SITES。
#
# 站点: madou.lat（MacCMS 模板站，麻豆/日系 AV 混合库）
# 结构（真机/PC 实测）:
#   - 列表: /list/{cat}-{p}.html，24 卡/页（cat 1=电影 2=连续剧 3=综艺 4=动漫），
#     卡片 article.vod-card → a[href=/html/{id}.html] + .poster img + <strong>标题</strong>；
#     首页 / 有 60 卡（同样 vod-card 结构）。
#   - 详情: /html/{id}.html（正文页无播放信息，只有“立即播放”链接）。
#   - 播放: /play/{id}-1-1.html → `var player_aaaa = {...}` JSON；
#     `encrypt:1` 时 url 字段是整串 URL 编码 → unquote 后才是 master m3u8。
#   - 两级 HLS: master 仅 98B，指向 2000kb/hls/index.m3u8；再拉才是分片表
#     （实测 2482 段 / 124 分钟完整正片）。
#   - 分片 AES-128（#EXT-X-KEY，key 在独立域 hsckey.*），ExoPlayer 原生可解；
#     防盗链仅 UA 过滤，带 Chrome UA 即 200/206。
#   ⚠ 三个域相互独立（m3u8 域 / 分片域 / key 域），任一被墙即不可播；
#     且 2000kbps 码率要求出口 > 250KB/s，带宽不足会持续缓冲（2026-12-08 实测
#     某出口仅 126-176KB/s，全链路 200/206 但播不顺）。
#   ⚠ 目录页“第 N / M 页”文案与实际页码不一致（实测 /list/1-1 显示 3410），
#     但不同 pn 返回不同内容，按 pn 递增翻页有效。

import json
import re
from urllib.parse import unquote

import aggnet

from ._common import _clean_cover, _is_ad_post

_MADOU_BASE = "https://madou.lat"
_MADOU_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
# 卡片块：article.vod-card（列表/首页同构）
_CARD_RE = re.compile(r'<article class="vod-card">(.*?)</article>', re.S)
# player_aaaa 对象（JSON 双引号；末尾可能带分号/换行）
_PLAY_RE = re.compile(r"player_aaaa\s*=\s*(\{.*?\})\s*;?\s*</script>", re.S)


def _s(x):
    if isinstance(x, bytes):
        return x.decode("utf-8", "ignore")
    return x or ""


def _madou_play_url(page_url):
    """详情页 URL → 播放页 URL（/play/{id}-1-1.html）；非详情页原样返回。"""
    m = re.search(r"/html/(\d+)\.html", page_url or "")
    if not m:
        return page_url or ""
    return "%s/play/%s-1-1.html" % (_MADOU_BASE, m.group(1))


def parse_madou_list(html):
    """列表解析（首页/分类页通用）：article.vod-card → href/封面/标题。
    无播放量/时长字段（源站卡片不含）。"""
    h = _s(html)
    items = []
    seen = set()
    for m in _CARD_RE.finditer(h):
        chunk = m.group(1)
        ma = re.search(r'href="(/html/(\d+)\.html)"', chunk)
        if not ma:
            continue
        vid = ma.group(2)
        if vid in seen:
            continue
        seen.add(vid)
        mt = re.search(r"<strong>(.*?)</strong>", chunk, re.S)
        title = re.sub(r"<[^>]+>", "", mt.group(1)).strip() if mt else ""
        if not title or _is_ad_post(title):
            continue
        mi = re.search(r'<img[^>]+src="([^"]+)"', chunk)
        cover = _clean_cover(mi.group(1)) if mi else ""
        items.append(
            {
                "title": title,
                "views": 0,
                "duration": "",
                "cover": cover,
                "page_url": _MADOU_BASE + ma.group(1),
                "tags": "",
                "section": "",
                "type": "video",
            }
        )
    return items


def play_madou(page_url):
    """详情页 → 播放页 player_aaaa → unquote → master m3u8。
    两级 HLS / AES-128 由 ExoPlayer 原生处理，这里只交 master 直链。"""
    play_url = _madou_play_url(page_url)
    data, code, _ = aggnet.http_get(
        play_url,
        referer=page_url or (_MADOU_BASE + "/"),
        headers={"User-Agent": _MADOU_UA},
        retries=0,
        timeout=15,
    )
    if code != 200 or not data:
        return {
            "direct_url": "",
            "play_type": "",
            "error": "播放页获取失败(code=%s)，可能是网络出口被拦或源站改版" % code,
        }
    h = _s(data)
    m = _PLAY_RE.search(h)
    if not m:
        return {"direct_url": "", "play_type": "", "error": "未找到 player_aaaa（源站模板可能改版）"}
    try:
        j = json.loads(m.group(1))
    except Exception:
        return {"direct_url": "", "play_type": "", "error": "player_aaaa 解析失败"}
    u = str(j.get("url") or "").strip()
    if str(j.get("encrypt")) == "1":
        u = unquote(u)
    if not u.startswith("http") or ".m3u8" not in u:
        return {"direct_url": "", "play_type": "", "error": "未找到 m3u8 直链"}
    return {"direct_url": u, "play_type": "m3u8", "videos": [u], "error": ""}


from . import _common as _C  # noqa: E402  (文件底部注册，与其余适配器一致)

_C.SITES["madou"] = {
    "name": "麻豆",
    # 2026-12-08 破解（完整记录见 docs/sites-notes.md madou 节）：
    #   MacCMS；详情页无播放信息，播放页 player_aaaa + encrypt=1 的 URL 编码；
    #   master→media 两级 HLS；分片 AES-128（key 独立域）。
    #   timeout=12：避开 _fetch_page 的 slow 分支（timeout>10 → retries=2 白等）。
    "pages": [
        {"url": _MADOU_BASE + "/", "tag": "最新"},
        {"url": _MADOU_BASE + "/list/1-{p}.html", "tag": "电影"},
        {"url": _MADOU_BASE + "/list/2-{p}.html", "tag": "连续剧"},
        {"url": _MADOU_BASE + "/list/3-{p}.html", "tag": "综艺"},
        {"url": _MADOU_BASE + "/list/4-{p}.html", "tag": "动漫"},
    ],
    "parse": parse_madou_list,
    "play": play_madou,
    "headers": {
        "User-Agent": _MADOU_UA,
        "Referer": _MADOU_BASE + "/",
    },
    "timeout": 12,
}
