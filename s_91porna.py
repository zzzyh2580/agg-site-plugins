# -*- coding: utf-8 -*-
# M2 拆分: 站 [91porna] 专属代码。由 tools 生成; conf 于文件底部注册进 _common.SITES。

from . import _common as _C

import json
import re
import aggnet
from urllib.parse import urljoin
from bs4 import BeautifulSoup

from ._common import (
    _cover_scheme_fix,
)
from ._templates import collect_http_urls, kv_base

# ---------------- 91porna(2026-11-25 新取流接口) ----------------
# 站点基址常量(域名漂移时改一处; 列表/取流接口/Referer 全部引用)
# 【2026-12-15 P2-8】改用共享模板 kv_base(原手写缓存逻辑迁到 _templates.kv_base)
_P91_BASE = "https://91porna.com"
_p91_base = kv_base(_P91_BASE, "91porna_base")


def parse_91porna_list(html):
    soup = BeautifulSoup(html, "html.parser")
    items = []
    seen = set()
    for li in soup.select("ul.video-items > li"):
        a = li.select_one("a[href*='detail?video_key=']")
        if not a or not a.get("href"):
            continue
        href = a["href"]
        m = re.search(r"video_key=(\w+)", href)
        if not m or m.group(1) in seen:
            continue
        seen.add(m.group(1))
        img = li.select_one("img")
        cover = ""
        if img:
            cover = img.get("data-src") or img.get("src") or ""
            # 【P2-C】协议相对 // 补全(否则被 _clean_cover 静默清空)
            cover = _cover_scheme_fix(cover)
            if cover.startswith("data:") or "poster_loading" in cover:
                cover = ""
        title = img.get("alt") if img and img.get("alt") else ""
        if not title:
            t2 = li.select_one(".line-clamp-2")
            title = t2.get_text(strip=True) if t2 else "91Porna #" + m.group(1)
        duration = ""
        dm = li.select_one(".text-sm.opacity-50") or li.select_one(".duration")
        if dm:
            duration = dm.get_text(strip=True)
        items.append(
            {
                "title": title,
                "views": 0,
                "duration": duration,
                "cover": cover,
                "page_url": urljoin(_p91_base(), href),
                "tags": "",
                "type": "video",
            }
        )
    return items


def _p91_collect_urls(obj, out):
    """递归收集 JSON 内全部 http(s) 播放地址(m3u8/mp4), 顺序稳定去重(委托共享模板)。"""
    for u in collect_http_urls(obj):
        if u not in out:
            out.append(u)


def play_91porna(page_url, _html=None):
    """取流(2026-11-25 源站改版后): POST /api/videos/{vkey}/playback。
    旧 detail_play.js?img=&u= 签名接口已下线 — 详情页 packer 词表不再含 160 位
    hex u, 旧逻辑必报「未找到视频签名(源站改版)」; 新接口直接返回明文 HLS
    (data.streams.main)。_html 参数保留仅为兼容 enrich 复用调用签名。"""
    vkey = ""
    mv = re.search(r"video_key=(\w+)", page_url or "")
    if mv:
        vkey = mv.group(1)
    if not vkey:
        return {"direct_url": "", "play_type": "", "error": "详情页缺少 video_key"}
    cover = ""
    try:
        import aggstore as _ast

        cover = _ast.get_kv("p91a_c2_" + vkey, "") or ""
    except Exception:
        cover = ""
    api = _p91_base() + "/api/videos/%s/playback" % vkey
    data2, code2, _ = aggnet.http_get(
        api,
        referer=_p91_base() + "/",
        method="POST",
        body=b"{}",
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json, text/plain, */*",
            "X-Requested-With": "XMLHttpRequest",
            "Origin": _p91_base(),
        },
        throttle=False,
        timeout=15,
        retries=0,
    )
    if code2 != 200 or not data2:
        return {
            "direct_url": "",
            "play_type": "",
            "error": "取流接口失败(HTTP %s), 可能为会员/地区限制; 稍后重试" % code2,
        }
    txt = data2.decode("utf-8", "ignore")
    j = None
    try:
        j = json.loads(txt)
    except Exception:
        j = None
    if isinstance(j, dict):
        cd = j.get("code")
        ok = cd in (None, 0, 200, "0", "200") and j.get("success") is not False
        if not ok:
            msg = j.get("message") or j.get("msg") or "源站拒绝取流"
            return {"direct_url": "", "play_type": "", "error": str(msg)[:120]}
    cands = []
    if isinstance(j, dict):
        d = j.get("data") if isinstance(j.get("data"), dict) else j
        _p91_collect_urls(d.get("streams") or {}, cands)
        _p91_collect_urls(d.get("videos") or [], cands)
    if not cands:
        # 兜底: 无论 JSON 形态, 抓第一个 m3u8/mp4 明文地址
        m = re.search(r'https?://[^"\\\s]+?\.(?:m3u8|mp4)[^"\\\s]*', txt)
        if m:
            cands.append(m.group(0))
    if not cands:
        return {
            "direct_url": "",
            "play_type": "",
            "error": "源站未返回播放地址(可能为会员视频或需登录)",
        }
    du = cands[0]
    return {
        "direct_url": du,
        "play_type": "m3u8" if ".m3u8" in du.lower() else "mp4",
        "videos": cands,
        "error": "",
        "cover": cover,
    }


_C.SITES["91porna"] = {
    "name": "91Porna",
    "pages": [
        {
            "url": _p91_base() + "/comic/index/video?category=play",
            "tag": "最新",
        },
        {
            "url": _p91_base() + "/comic/index/video?category=original",
            "tag": "国产原创",
        },
        {
            "url": _p91_base() + "/comic/index/video?category=now_month_hot",
            "tag": "热门排行",
        },
        {
            "url": _p91_base() + "/comic/index/search?keyword=%E6%8E%A2%E8%8A%B1",
            "tag": "91探花",
        },
        {
            "url": _p91_base() + "/comic/index/search?keyword=%E7%86%9F%E5%A5%B3",
            "tag": "熟女",
        },
        {
            "url": _p91_base() + "/comic/index/search?keyword=%E8%90%9D%E8%8E%89",
            "tag": "萝莉",
        },
        {
            "url": _p91_base() + "/comic/index/search?keyword=%E5%8A%A8%E6%BC%AB",
            "tag": "动漫",
        },
    ],
    "parse": parse_91porna_list,
    "play": play_91porna,
}
