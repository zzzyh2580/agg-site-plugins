# -*- coding: utf-8 -*-
# 站 [xvideos] 专属代码（2026-12-15 新增，解析逻辑参考 Hentai-Park assets/sources/xvideos.js）。
# 列表 div.thumb-block 卡片；播放从详情页 html5player.setVideoUrlHigh/Low(...) 静态提取 MP4。

from . import _common as _C

import re
import aggnet
from urllib.parse import urljoin
from bs4 import BeautifulSoup

_XV_BASE = "https://www.xvideos.com"
_XV_ID_RE = re.compile(r"^/video\.([a-z0-9]{5,32})/([a-zA-Z0-9_%./-]+)$")


def _xv_page(url, pn):
    """xvideos 分页: /best 为第 1 页, 第 N 页 = /best/N（Hentai-Park 同款）。"""
    if pn <= 1:
        return url
    return url.rstrip("/") + "/%d" % pn


def _xv_cards(html):
    soup = BeautifulSoup(html or "", "html.parser")
    items = []
    seen = set()
    for c in soup.select("div.thumb-block"):
        a = c.select_one(".title a[href]") or c.select_one("a[href^='/video.']")
        img = c.select_one("img")
        if not a or not img:
            continue
        href = a.get("href") or ""
        title = a.get_text(strip=True)
        cover = img.get("data-src") or img.get("src") or ""
        if not href or not title or not cover.startswith("https://"):
            continue
        path = href.split("?")[0]
        if not path.startswith("/"):
            path = "/" + path
        m = _XV_ID_RE.match(path)
        if not m:
            continue
        enc = m.group(1)
        if enc in seen:
            continue
        seen.add(enc)
        dur = c.select_one(".duration")
        items.append({
            "title": title,
            "views": 0,
            "duration": dur.get_text(strip=True) if dur else "",
            "cover": cover,
            "page_url": urljoin(_XV_BASE + "/", path),
            "tags": "",
            "type": "video",
        })
    return items


def parse_xvideos_list(html):
    return _xv_cards(html)


def play_xvideos(page_url):
    data, code, _ = aggnet.http_get(page_url, headers={"Referer": _XV_BASE + "/"}, timeout=25, retries=1)
    if code != 200 or not data:
        return {"direct_url": "", "play_type": "", "error": "详情页请求失败(HTTP %s)" % code}
    html = data.decode("utf-8", "ignore")
    vids = []
    seen = set()
    for label, meth in (("高清", "setVideoUrlHigh"), ("标清", "setVideoUrlLow")):
        m = re.search(r"html5player\.%s\(['\"]([^'\"\s]+)['\"]\)" % meth, html)
        if not m:
            continue
        u = m.group(1).replace("\\/", "/")
        if not u.startswith("http"):
            u = urljoin(_XV_BASE + "/", u)
        if u in seen:
            continue
        seen.add(u)
        vids.append({"url": u, "label": label, "quality": 0, "format": "mp4",
                     "headers": {"Referer": page_url}})
    if not vids:
        return {"direct_url": "", "play_type": "", "error": "未找到可用的 MP4 清晰度"}
    return {"direct_url": vids[0]["url"], "play_type": "mp4", "videos": vids, "error": ""}


_C.SITES["xvideos"] = {
    "name": "XVideos",
    "pages": [
        {"url": _XV_BASE + "/best", "tag": "排行榜"},
    ],
    "parse": parse_xvideos_list,
    "play": play_xvideos,
    "page_url": _xv_page,
    "headers": {"Referer": _XV_BASE + "/"},
    "timeout": 25,
}
