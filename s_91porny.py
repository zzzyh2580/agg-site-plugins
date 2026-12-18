# -*- coding: utf-8 -*-
# M2 拆分: 站 [91porny] 专属代码。由 tools 生成; conf 于文件底部注册进 _common.SITES。

from . import _common as _C

import re
import threading
import time
import aggnet
from bs4 import BeautifulSoup

from ._common import (
    _full,
    _int_views,
    _og_cover_from_html,
)

# 【2026-08-26 爬取优化】封面 URL 正则模块级预编译(原在每卡片循环内 re.search
# 传字面量, 每页 ~28 卡片重复走 re 内部缓存查找; 预编译省查找+哈希开销, pattern 不变)
_P91Y_COVER_RE = re.compile(r"url\('?([^')\"]+)")


def parse_91porny_list(html):
    soup = BeautifulSoup(html, "html.parser")
    items = []
    for card in soup.select("div.video-elem"):
        a = card.select_one("a.title")
        if not a or not a.get("href"):
            continue
        title = a.get_text(strip=True)
        views = 0
        for tm in card.select("div.text-muted"):
            v = _int_views(tm.get_text())
            if v:
                views = v
                break
        dur = card.select_one("small.layer")
        duration = dur.get_text(strip=True) if dur else ""
        img = card.select_one("div.img")
        cover = ""
        if img and img.get("style"):
            m = _P91Y_COVER_RE.search(img["style"])  # 【2026-08-26 爬取优化】预编译
            if m:
                cover = m.group(1).strip()
        if cover.startswith("//"):
            cover = "https:" + cover  # 协议相对 URL 补全(否则被 _clean_cover 过滤成空)
        href = _full(a["href"], _p91y_base())
        tags = []
        for tm in card.select("a[href*='/tags/'], a[href*='/category/']"):
            t = tm.get_text(strip=True)
            if t:
                tags.append(t)
        items.append(
            {
                "title": title,
                "views": views,
                "duration": duration,
                "cover": cover,
                "page_url": href.replace("/viewhd/", "/view/"),
                "tags": ",".join(tags[:6]),
                "type": "video",
            }
        )
    return items


# 91porny 直链可达性进程内缓存(2026-08-15 深度优化):
# 蝌蚪窝 get_file mp4(302 -> cdnkd.jiuse3.cloud)实测 urllib/curl/浏览器三重 404 —
# 源站 CDN 路径已失效; 负结果缓存 5 分钟免每次播放重复探测(真机出口不同可能 200,
# 探测通过即正常放行)。
_P91Y_URL_CACHE = {}  # url -> (ok, ts)
_P91Y_URL_TTL = 300
_P91Y_CACHE_LOCK = threading.Lock()


def _p91y_probe(u):
    """蝌蚪窝 mp4 直链轻量探测(Range 0-0, retries=0, 快速失败)。
    返回 True=可播/不可判定(200/206/网络抖动 — 不阻塞, 播放器与 selfHeal 兜底)/
    False=确定死链(404/403 等确定失败); 确定结果缓存 5 分钟。"""
    if not u or not u.startswith("http"):
        return True
    now = time.time()
    with _P91Y_CACHE_LOCK:
        hit = _P91Y_URL_CACHE.get(u)
        if hit and now - hit[1] < _P91Y_URL_TTL:
            return hit[0]
    ok = False
    try:
        data, code, _ = aggnet.http_get(
            u,
            timeout=5,
            retries=0,
            throttle=False,
            headers={"Range": "bytes=0-0"},
            max_bytes=2048,
        )
        if code == 0:
            return True  # 网络失败(不可判定) — 保守放行, 不缓存
        ok = code in (200, 206) and data is not None
    except Exception:
        return True  # 同上, 保守放行, 不缓存
    with _P91Y_CACHE_LOCK:
        _P91Y_URL_CACHE[u] = (ok, now)
        if len(_P91Y_URL_CACHE) > 500:
            for k in sorted(_P91Y_URL_CACHE, key=lambda k: _P91Y_URL_CACHE[k][1])[:250]:
                _P91Y_URL_CACHE.pop(k, None)
    return ok


def play_91porny(page_url, _html=None):
    # _html 参数(2026-08-15 S7a): enrich_detail 已抓同一详情页时直接复用,
    # 点播放 0 请求秒开(play_cache 预热); 单独调用行为不变
    if _html is None:
        data, code, _ = aggnet.http_get(page_url)
        if code != 200 or not data:
            return {"direct_url": "", "play_type": "", "error": "详情页临时限流(code=403), 请等几秒后重试; 多次失败请换 VPN 节点"}
        txt = data.decode("utf-8", "ignore")
    else:
        txt = _html
    # data-src 优先(懒加载模板), 独立非贪婪正则 — 旧 `[^>]*(?:data-src|src)`
    # 贪婪回溯在 src 位于 data-src 之后时取到占位 src(行为加固, 成功路径不变)
    m = re.search(r'<video[^>]*?data-src="([^"]+)"', txt) or re.search(
        r'<video[^>]*?src="([^"]+)"', txt
    )
    if m:
        u = m.group(1).replace("&amp;", "&")
        if u.startswith("//"):
            u = "https:" + u  # 协议相对补全(与列表封面同教训)
        # 2026-08-15 实测: 主站 = cdn2.jiuse3.cloud m3u8; 蝌蚪窝 = cdn.cdnkdjs.com
        # get_file mp4。按扩展名定 play_type(曾硬编码 m3u8 → 蝌蚪窝 mp4 被 HLS
        # 解析器处理必黑屏, 与 aimeimei 同教训)。
        ptype = "m3u8" if re.search(r"\.m3u8($|[?&])", u, re.I) else "mp4"
        if ptype == "mp4" and not _p91y_probe(u):
            # 【2026-08-26 P2 修复】归因按 host 区分(原统一"蝌蚪窝失效" — 主站
            # mp4 形态同样走此分支, 误导排查): cdnkdjs/get_file = 蝌蚪窝, 其余主站
            try:
                _h = u.split("/")[2].lower()
            except Exception:
                _h = ""
            if "cdnkdjs" in _h or "get_file" in u:
                msg = "蝌蚪窝源站 CDN 失效(404), 请在源站打开观看"
            else:
                msg = "视频直链探测失败(源站已删或风控拦截), 可稍后重试或在源站打开"
            return {
                "direct_url": "",
                "play_type": "",
                "error": msg,
            }
        return {
            "direct_url": u,
            "play_type": ptype,
            "error": "",
            "cover": _og_cover_from_html(txt),
        }
    return {"direct_url": "", "play_type": "", "error": "未找到播放源"}


# ---------------- KV 化域名(2026-08-25 补齐, 仿 _qj_base 模式) ----------------
# 域名漂移时 call("kv_set",["<kv键>","https://新域"]) 免重编译换域;
# 5min memo; SITES 注册的 pages 绝对 URL 在模块导入时物化, kv 换域后重启进程全量生效。

_P91Y_BASE_DEFAULT = "https://www.91porny.com"
_P91Y_BASE_CACHE = {"ts": 0.0, "val": ""}


def _p91y_base():
    import time as _t

    now = _t.time()
    c = _P91Y_BASE_CACHE
    if c["val"] and now - c["ts"] < 300:
        return c["val"]
    b = _P91Y_BASE_DEFAULT
    try:
        import aggstore

        raw = (aggstore.get_kv("91porny_base", "") or "").strip()
        if raw.startswith("http"):
            b = raw.rstrip("/")
    except Exception:
        pass
    c["val"] = b
    c["ts"] = now
    return b


_C.SITES["91porny"] = {
    "name": "91Porny",
        # 【2026-08-26 爬取优化】显式超时(原 None=默认 8s, 显式化便于按站调优)
        "timeout": 8,
    # 2026-08-13 实测: 主站 /video?page={p} 只有前 5 页(page=6 返回空);
    # 真实分页 = /video/category/{cat}/{page}(如 latest/2 可翻 6463 页, 28 卡/页,
    # 详情链接 /video/view/, hd 分类详情 /video/viewhd/, parse 已 .replace 兼容);
    # 蝌蚪窝板块(/videos/*, 24 卡/页)ID 与主站不同, 列表可入库;
    # 播放 = cdn.cdnkdjs.com get_file mp4(2026-08-15 实测: 302 -> cdnkd.jiuse3.cloud
    # 且 urllib/curl/浏览器三重 404 = 源站 CDN 路径失效; play_91porny 探测死链
    # 快速返回提示走「在源站打开」, 探测通过(真机出口)正常 mp4 播放)
    "pages": [
        {"url": _p91y_base() + "/video/category/latest/{p}", "tag": "最新"},
        {"url": _p91y_base() + "/video/category/hd/{p}", "tag": "高清视频"},
        {
            "url": _p91y_base() + "/video/category/hot-list/{p}",
            "tag": "当前最热",
        },
        {
            "url": _p91y_base() + "/video/category/recent-favorite/{p}",
            "tag": "最近加精",
        },
        {
            "url": _p91y_base() + "/video/category/recent-rating/{p}",
            "tag": "最近得分",
        },
        {
            "url": _p91y_base() + "/video/category/nonpaid/{p}",
            "tag": "非付费",
        },
        {"url": _p91y_base() + "/video/category/ori/{p}", "tag": "91原创"},
        {
            "url": _p91y_base() + "/video/category/long-list/{p}",
            "tag": "10分钟+",
        },
        {
            "url": _p91y_base() + "/video/category/longer-list/{p}",
            "tag": "20分钟+",
        },
        # 【2026-08-26 用户决策】蝌蚪窝 3 分区移除(CDN 死链 2026-08-15 实测)
    ],
    "parse": parse_91porny_list,
    "play": play_91porny,
}
