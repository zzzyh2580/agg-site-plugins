# -*- coding: utf-8 -*-
# 站 [eporner] 专属代码（2026-12-15 新增，解析逻辑参考 Hentai-Park assets/sources/eporner.js）。
# 纯 JSON API：列表/详情走 /api/v2/video，播放走 hash → base36 变换 → /xhr/video/<id> 多清晰度 MP4。

from . import _common as _C

import json
import re
import aggnet
from urllib.parse import urljoin

_EP_BASE = "https://www.eporner.com"
_EP_API = _EP_BASE + "/api/v2/video"
_EP_HEADERS = {"Accept": "application/json", "Referer": _EP_BASE + "/"}


def _ep_item(v):
    if not isinstance(v, dict):
        return None
    vid = str(v.get("id") or "").strip()
    title = str(v.get("title") or "").strip()
    if not vid or not title:
        return None
    thumb = v.get("default_thumb") if isinstance(v.get("default_thumb"), dict) else {}
    cover = str(thumb.get("src") or v.get("thumb") or "")
    if not cover.startswith("https://"):
        cover = ""
    url = str(v.get("url") or "")
    if url:
        url = urljoin(_EP_BASE + "/", url)
    else:
        url = "%s/video-%s/" % (_EP_BASE, vid)
    return {
        "title": title,
        "views": 0,
        "duration": str(v.get("length_min") or ""),
        "cover": cover,
        "page_url": url,
        "tags": "",
        "type": "video",
    }


def parse_eporner_list(text):
    """API JSON -> items；非 JSON/无 videos 数组返回 []。"""
    try:
        j = json.loads(text or "")
    except Exception:
        return []
    rows = j.get("videos") if isinstance(j, dict) else None
    if not isinstance(rows, list):
        return []
    out = []
    for v in rows:
        it = _ep_item(v)
        if it:
            out.append(it)
    return out


def _b36(n):
    """int -> base36（等价 JS Number.prototype.toString(36)）。"""
    digits = "0123456789abcdefghijklmnopqrstuvwxyz"
    if n == 0:
        return "0"
    out = ""
    while n > 0:
        n, r = divmod(n, 36)
        out = digits[r] + out
    return out


def _ep_transform(h):
    """32 位 hex hash -> 4 段各 8 hex 转 base36 拼接（Hentai-Park eporner.js 同款）。"""
    return "".join(_b36(int(h[i:i + 8], 16)) for i in range(0, 32, 8))


def _ep_hash_from_html(html):
    m = re.search(r"EP\.video\.player\.hash\s*=\s*['\"]([a-f0-9]{32})['\"]", html or "", re.I)
    return m.group(1) if m else ""


def play_eporner(page_url):
    m = re.search(r"video-([A-Za-z0-9]{1,32})", page_url or "")
    if not m:
        return {"direct_url": "", "play_type": "", "error": "无法识别视频编号"}
    vid = m.group(1)
    # 1) API 拿 hash
    api_url = "%s/id/?id=%s&format=json" % (_EP_API, vid)
    # 【2026-12-16】分步 20s×3 在慢网/VPN 下会 >20s 触发自检超时; 改为 8s/步(最坏 24s),
    # API 明确 404/410 直接返回已删除, 不再拖去慢页兜底
    data, code, _ = aggnet.http_get(api_url, headers=_EP_HEADERS, timeout=8, retries=0)
    if code in (404, 410):
        return {"direct_url": "", "play_type": "", "error": "视频不存在或已删除(HTTP %s)" % code}
    h = ""
    if code == 200 and data:
        try:
            j = json.loads(data.decode("utf-8", "ignore"))
            v = j.get("video") if isinstance(j, dict) else None
            if not isinstance(v, dict):
                v = j if isinstance(j, dict) else {}
            h = str(v.get("hash") or "")
        except Exception:
            h = ""
    # 2) 兜底：详情页里找 hash
    if len(h) != 32:
        page_html, code2, _ = aggnet.http_get(page_url, headers=_EP_HEADERS, timeout=8, retries=0)
        if code2 == 200 and page_html:
            h = _ep_hash_from_html(page_html.decode("utf-8", "ignore"))
    if len(h) != 32:
        return {"direct_url": "", "play_type": "", "error": "未找到视频 hash（可能改版或该视频无可用 MP4）"}
    # 3) /xhr/video/<id> 拿多清晰度 MP4
    xurl = "%s/xhr/video/%s?hash=%s&device=generic&domain=www.eporner.com&fallback=false" % (
        _EP_BASE, vid, _ep_transform(h))
    xb, xc, _ = aggnet.http_get(xurl, headers=_EP_HEADERS, timeout=8, retries=0)
    if xc != 200 or not xb:
        return {"direct_url": "", "play_type": "", "error": "媒体接口请求失败(HTTP %s)" % xc}
    try:
        mj = json.loads(xb.decode("utf-8", "ignore"))
    except Exception:
        return {"direct_url": "", "play_type": "", "error": "媒体接口返回无效数据"}
    srcs = mj.get("sources") if isinstance(mj, dict) else None
    mp4 = srcs.get("mp4") if isinstance(srcs, dict) else None
    if not isinstance(mp4, dict):
        mp4 = srcs if isinstance(srcs, dict) else {}
    vids = []
    for label, entry in mp4.items():
        u = entry if isinstance(entry, str) else ((entry or {}).get("src") if isinstance(entry, dict) else "")
        if not isinstance(u, str) or not u.startswith("https://"):
            continue
        q = re.sub(r"\D", "", str(label)) or ""
        quality = int(q) if q else 0
        vids.append({
            "url": u,
            "quality": quality,
            "label": ("%dP" % quality) if quality else str(label),
            "format": "mp4",
            "headers": {"Referer": _EP_BASE + "/"},
        })
    vids.sort(key=lambda x: -x.get("quality", 0))
    if not vids:
        return {"direct_url": "", "play_type": "", "error": "未找到可用 MP4 地址"}
    return {"direct_url": vids[0]["url"], "play_type": "mp4", "videos": vids, "error": ""}


_C.SITES["eporner"] = {
    "name": "Eporner",
    "pages": [
        {"url": _EP_API + "/search/?query=all&per_page=20&page={p}&order=top-weekly&format=json", "tag": "本周热门"},
        {"url": _EP_API + "/search/?query=all&per_page=20&page={p}&order=latest&format=json", "tag": "最新"},
        {"url": _EP_API + "/search/?query=all&per_page=20&page={p}&order=top-rated&format=json", "tag": "评分"},
        {"url": _EP_API + "/search/?query=all&per_page=20&page={p}&order=most-popular&format=json", "tag": "热门"},
    ],
    "parse": parse_eporner_list,
    "play": play_eporner,
    "headers": _EP_HEADERS,
    "timeout": 20,
}
