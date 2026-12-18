# -*- coding: utf-8 -*-
# 站 [jable] 专属代码（2026-12-15 新增，解析逻辑参考 Hentai-Park assets/sources/jable.js）。
# 列表 .video-img-box 卡片；播放从详情页 hlsUrl = 'https://.../index.m3u8' 静态提取 HLS。

from . import _common as _C

import re
import aggnet
from urllib.parse import urljoin, urlsplit, urlunsplit
from bs4 import BeautifulSoup

_JB_BASE = "https://jable.tv"
_JB_ID_RE = re.compile(r"/videos/([a-z0-9][a-z0-9-]{1,120})/")


def _jb_page(url, pn):
    """jable 分页: 第 1 页原 URL, 第 N 页 = 路径 + N/（query 保留在尾）。"""
    if pn <= 1:
        return url
    sp = urlsplit(url)
    path = sp.path if sp.path.endswith("/") else sp.path + "/"
    return urlunsplit((sp.scheme, sp.netloc, path + str(pn) + "/", sp.query, sp.fragment))


def parse_jable_list(html):
    soup = BeautifulSoup(html or "", "html.parser")
    items = []
    seen = set()
    for card in soup.select(".video-img-box"):
        a = card.select_one(".detail a[href]")
        img = card.select_one(".img-box img")
        if not a or not img:
            continue
        href = a.get("href") or ""
        m = _JB_ID_RE.search(href)
        if not m:
            continue
        vid = m.group(1)
        if vid in seen:
            continue
        title = a.get_text(strip=True)
        cover = img.get("data-src") or img.get("src") or ""
        if not title or not cover.startswith("https://"):
            continue
        seen.add(vid)
        lab = card.select_one(".label")
        items.append({
            "title": title,
            "views": 0,
            "duration": lab.get_text(strip=True) if lab else "",
            "cover": cover,
            "page_url": urljoin(_JB_BASE + "/", "videos/%s/" % vid),
            "tags": "",
            "type": "video",
        })
    return items


def play_jable(page_url):
    m = _JB_ID_RE.search(page_url or "")
    if not m:
        return {"direct_url": "", "play_type": "", "error": "无法识别视频编号"}
    vid = m.group(1)
    url = _JB_BASE + "/videos/" + vid + "/"
    data, code, _ = aggnet.http_get(url, headers={"Referer": _JB_BASE + "/"}, timeout=25, retries=1)
    if code != 200 or not data:
        return {"direct_url": "", "play_type": "", "error": "详情页请求失败(HTTP %s)" % code}
    html = data.decode("utf-8", "ignore")
    hm = re.search(r"\bhlsUrl\s*=\s*['\"](https://[^'\"\s]+)['\"]", html)
    if not hm:
        return {"direct_url": "", "play_type": "", "error": "未找到 HLS 播放地址"}
    u = hm.group(1)
    if ".m3u8" not in u.lower():
        return {"direct_url": "", "play_type": "", "error": "播放地址不是 HLS 清单"}
    return {
        "direct_url": u,
        "play_type": "m3u8",
        "videos": [{"url": u, "label": "原画", "quality": 1080, "format": "hls",
                    "headers": {"Referer": url, "Origin": _JB_BASE}}],
        "error": "",
    }


_C.SITES["jable"] = {
    "name": "JableTV",
    "pages": [
        {"url": _JB_BASE + "/hot/?sort_by=video_viewed_week", "tag": "本周热门"},
        {"url": _JB_BASE + "/hot/?sort_by=video_viewed_today", "tag": "今日热门"},
        {"url": _JB_BASE + "/latest-updates/", "tag": "最近更新"},
        {"url": _JB_BASE + "/new-release/", "tag": "最新上市"},
    ],
    "parse": parse_jable_list,
    "play": play_jable,
    "page_url": _jb_page,
    "headers": {"Referer": _JB_BASE + "/"},
    "timeout": 25,
}
