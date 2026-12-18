# -*- coding: utf-8 -*-
# M2 拆分: 站 [papalah] 专属代码。由 tools 生成; conf 于文件底部注册进 _common.SITES。

from . import _common as _C

import json
import re
import time
import aggnet
from urllib.parse import unquote, urljoin
from bs4 import BeautifulSoup

from ._common import (
    _full,
    _og_cover_from_html,
)

# ---------------- papalah(混淆数组拼接) ----------------
_PAP_BASE = "https://www.papalah.com"
_PAP_BASE_CACHE = {"ts": 0.0, "val": ""}


def _pap_base():
    """papalah 基址(kv 覆盖 > 默认): 域名漂移时 call("kv_set",
    ["papalah_base","https://新域"]) 免重编译换域(仿 _qj_base 模式, 2026-08-25
    补齐)。5min memo; SITES 注册的 pages 绝对 URL 在模块导入时物化, kv 换域后
    重启进程全量生效。"""
    now = time.time()
    c = _PAP_BASE_CACHE
    if c["val"] and now - c["ts"] < 300:
        return c["val"]
    b = _PAP_BASE
    try:
        import aggstore

        v = (aggstore.get_kv("papalah_base", "") or "").strip()
        if v.startswith("http"):
            b = v.rstrip("/")
    except Exception:
        pass
    c["val"] = b
    c["ts"] = now
    return b


def parse_papalah_list(html):
    soup = BeautifulSoup(html, "html.parser")
    items = []
    by_vid = {}  # vid -> (index, item): 缩略图 a 先出现(文本=时长), 标题 a 后出现 —
    # 若先到的占了去重位, 后到的真实标题被丢 → 用 dict 累积, 占位标题可被真实标题替换
    for a in soup.find_all("a", href=True):
        href = a["href"]
        m = re.search(r"v/(\d+)/", href)
        if not m:
            continue
        vid = m.group(1)
        title = a.get("title") or a.get_text(strip=True) or "Papalah #" + vid
        # 缩略图 a 的文本可能是时长(MM:SS 形态), 若恰无 title 属性会把时长当标题
        # (实测卡片均带 title; 防站方丢 title 属性后误打标)
        placeholder = False
        # 【2026-08-23 修复】占位时长判定补 H:MM:SS 形态(旧 ^\d{1,2}:\d{2}$ 不识
        # 三段时长 → 长视频时长被当标题)
        if a.get("title") is None and re.match(
            r"^\d{1,2}:\d{2}(?::\d{2})?$", title.strip()
        ):
            title = "Papalah #" + vid
            placeholder = True
        card = a.find_parent(["div", "li"])
        cover = ""
        duration = ""
        if card:
            img = card.select_one("img.lazy, img")
            if img:
                cover = img.get("data-src") or img.get("src") or ""
                if (
                    cover.startswith("data:")
                    or cover.startswith("images/")
                    or cover.startswith("javascript:")
                ):
                    cover = ""
                elif cover and not cover.startswith("http"):
                    cover = urljoin(_pap_base(), cover)
            d = card.select_one(".v-duration, .duration")
            if d:
                duration = d.get_text(strip=True)
        if vid in by_vid:
            idx, old = by_vid[vid]
            # 占位(时长当标题)遇真实标题 → 替换; 否则保留先到的
            # 【2026-08-26 P3 修复】占位分支原 continue 直接丢 thumb 锚的
            # cover/duration(DOM 顺序 title 先到时整页无封面); 改为无条件回填空字段
            if placeholder and not old["title"].startswith("Papalah #"):
                if cover and not old["cover"]:
                    old["cover"] = cover
                if duration and not old["duration"]:
                    old["duration"] = duration
                items[idx] = old
                continue
            if not placeholder and old["title"].startswith("Papalah #"):
                old.update(
                    title=title,
                    duration=duration or old["duration"],
                    cover=cover or old["cover"],
                    page_url=_full(href, _pap_base()),
                )
                items[idx] = old
            continue
        it = {
            "title": title,
            "views": 0,
            "duration": duration,
            "cover": cover,
            "page_url": _full(href, _pap_base()),
            "tags": "",
            "type": "video",
        }
        by_vid[vid] = (len(items), it)
        items.append(it)
    return items


def play_papalah(page_url, _html=None):
    # _html 参数(2026-08-15 S7a): enrich 复用已抓详情页 → 点播放 0 请求秒开
    if _html is None:
        data, code, _ = aggnet.http_get(page_url)
        if code != 200 or not data:
            return {"direct_url": "", "play_type": "", "error": "详情页临时限流(code=403), 请等几秒后重试; 多次失败请换 VPN 节点"}
        html = data.decode("utf-8", "ignore")
    else:
        html = _html
    m = re.search(
        r'(?:const|var|let)\s+\w+\s*=\s*(\[".*?"\]);[\s\S]{0,3000}?(?:const|var|let)\s+\w+\s*=\s*(\[[\d,\s]*\]);',
        html,
    )
    if m:
        try:
            arr = json.loads(m.group(1))
            order = json.loads(m.group(2).replace(" ", ""))
            # order.index 每次 O(n) 遍历 → 预建值->位置索引(数组虽小, 规范且可读)
            pos = {v: i for i, v in enumerate(order)}
            s2 = "".join(arr[pos[i]] for i in range(len(order)))
            u = unquote(s2)
            # .replace 只在匹配片段**之后**的播放器 JS 尾部搜索(曾搜 m.group(0)
            # 片段内部 — 片段到第二个 const 就结束, 后面的 .replace(...) 调用在
            # 片段之外, 永远匹配不到, 白走 else 分支);
            # 搜索窗口 300→2000(2026-08-15 实测 .replace 距 m.end 248 字符,
            # 距 300 边界仅 52 字符, 源站微调即越界 — 扩大窗口防回归)
            tail = html[m.end() : m.end() + 2000]
            mt = re.search(r"\.replace\('([^']+)'", tail)
            if mt:
                u = u.replace(mt.group(1), "")
            else:
                u = re.sub(r"_[0-9a-f]{4,}$", "", u)
            if u.startswith("http"):
                # 【2026-08-25 P1 修复】play_type 按后缀判断(mp4/m3u8);
                # 此前硬写 mp4, m3u8 直链被 ExoPlayer 当 mp4 解析 → 403 黑屏
                # 实测: 5 样本 1 个是 m3u8(media.aiailah.com 强制 Referer)
                return {
                    "direct_url": u,
                    "play_type": "m3u8" if ".m3u8" in u.lower() else "mp4",
                    "error": "",
                    "cover": _og_cover_from_html(html),
                    "referer": _pap_base() + "/",
                }
            return {
                "direct_url": urljoin(_pap_base(), u),
                "play_type": "mp4",
                "error": "",
                "cover": _og_cover_from_html(html),
                "referer": _pap_base() + "/",
            }
        except Exception:
            pass
    m = re.search(
        r'https?://[^"\'<>\s]+\.mp4[^"\'<>\s]*', html.replace("\\/", "/"), re.I
    )
    if m:
        _u = m.group(0)
        return {
            "direct_url": _u,
            # 【2026-08-25 修复】play_type 按后缀判断(mp4/m3u8), 兜底分支也动态
            "play_type": "m3u8" if ".m3u8" in _u.lower() else "mp4",
            "error": "",
            "cover": _og_cover_from_html(html),
            "referer": _pap_base() + "/",
        }
    return {"direct_url": "", "play_type": "", "error": "未找到播放源"}


_C.SITES["papalah"] = {
    "name": "啪啪啦",
        # 【2026-08-26 爬取优化】显式超时(原 None=默认 8s, 显式化便于按站调优)
        "timeout": 8,
    "pages": [
        {"url": _pap_base() + "/", "tag": "最新"},
        {"url": _pap_base() + "/tag/自慰", "tag": "自慰"},
        {"url": _pap_base() + "/tag/自拍", "tag": "自拍"},
        {"url": _pap_base() + "/tag/做愛", "tag": "做愛"},
        {"url": _pap_base() + "/tag/內射", "tag": "內射"},
        {"url": _pap_base() + "/tag/台灣", "tag": "台灣"},
        {"url": _pap_base() + "/tag/明星", "tag": "明星"},
        {"url": _pap_base() + "/hot", "tag": "热门"},
        {"url": _pap_base() + "/favorite", "tag": "收藏最多"},
        {"url": _pap_base() + "/random", "tag": "随机"},
    ],
    "parse": parse_papalah_list,
    "play": play_papalah,
}
