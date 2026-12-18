# -*- coding: utf-8 -*-
# M2 拆分: 站 [missav] 专属代码。由 tools 生成; conf 于文件底部注册进 _common.SITES。

from . import _common as _C

import re
import time
import aggnet
from urllib.parse import urljoin
from bs4 import BeautifulSoup

# ---------------- missav(MissAV, 2026-08-14 破解) ----------------
# 完整记录见 docs/sites-notes.md missav 节。
# 域名现状: missav.ws 是原主域但 2026 起全量 CF managed challenge(urllib/无头
#   Edge/Playwright 全 403 "请稍候", 手机 VPN 直连也可能被按 IP 信誉拦);
#   missav.com 域名已易主(指向 Twitter IP 199.59.150.39); missav.ai/.to 403;
#   missav.icu 广告跳转页; missav.jp/.one 广告停放/日文停放页;
#   missav.si 停放域(aggnet domain_health 候选列表见 docs/sites-notes.md 1223-1229,
#   本模块 _missav_init 不探测 si 因 adstera 停放站 200 但内容无关);
#   **当前唯一可自动抓取 = missav.media**(Laravel SSR, urllib 直连 200 无 CF)。
# 结构: 列表分区页 /en/{slug}?page=N(12 卡/页); 详情 /en/{dvd_id};
#   zh locale = /{dvd_id}(无前缀)或 /cn/{dvd_id}, 中文标题。
# 播放: 详情页 HTML 内嵌 UUID(正则 [0-9a-f-]{36}, 同时出现在 seek 图数组与
#   混淆 eval 块) → https://surrit.mrstcdn.store/{uuid}/playlist.m3u8
#   master m3u8 三码率 360p/480p/720p(相对路径 360p/video.m3u8 等), 顶部
#   #EXT-X-TOKEN 忽略即可(实测分片不带 token 也 200); 分片 video{N}.jpeg
#   **伪图片防盗链**: content-type image/jpeg 但实为 MPEG-TS(0x47 魔数),
#   阿里云 OSS eu-central-1 直出, 无签名无 Referer 无付费墙, ExoPlayer 原生可播。
_MISSAV_BASE = "https://missav.media"
_MISSAV_BASE_CACHE = {"ts": 0.0, "val": ""}
_MISSAV_UUID = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
)
_MISSAV_PROBE_CACHE = {}  # uuid -> (ts, status); 直链状态 300s 内稳定


def _missav_base():
    """MissAV 站域: kv `missav_base` 覆盖 > 默认 _MISSAV_BASE(域名漂移换域免重编译,
    同 aggnet._yznb_base; 5 分钟内存缓存, kv 换域即时跟随)。当前可用域实测
    missav.media(missav.ws 全量 CF 人机挑战, .com 已易主, 其余停放) —
    换域时 kv 写入新可用域即可。"""
    now = time.time()
    c = _MISSAV_BASE_CACHE
    if (
        c["val"] and now - c["ts"] < 300
    ):  # 【P3-2】5min memo(原 24h 使 kv 换域最长一天不生效)
        return c["val"]
    b = _MISSAV_BASE
    try:
        import aggstore

        v = (aggstore.get_kv("missav_base", "") or "").strip()
        if v.startswith("http"):
            b = v.rstrip("/")
    except Exception:
        pass
    c["val"] = b
    c["ts"] = now
    return b


# 【2026-08-26 P3 修复】CDN 域抽常量 + kv 覆盖(原 3 处硬编码 surrit.mrstcdn.store,
# 站方换 CDN 域时 probe 恒 dead / play 报"防盗链变化"误导排查; kv `missav_cdn`
# 写入新域免重编译, 与 missav_base 同模式)
_MISSAV_CDN = "https://surrit.mrstcdn.store"
_MISSAV_CDN_CACHE = {"ts": 0.0, "val": ""}


def _missav_cdn():
    """m3u8 CDN 基址(kv `missav_cdn` 覆盖 > 默认): 换域时 call("kv_set",
    ["missav_cdn","https://新CDN域"]) 免重编译。5min memo 同 _missav_base。"""
    now = time.time()
    c = _MISSAV_CDN_CACHE
    if c["val"] and now - c["ts"] < 300:
        return c["val"]
    b = _MISSAV_CDN
    try:
        import aggstore

        v = (aggstore.get_kv("missav_cdn", "") or "").strip()
        if v.startswith("http"):
            b = v.rstrip("/")
    except Exception:
        pass
    c["val"] = b
    c["ts"] = now
    return b


def _missav_probe(uuid):
    """master m3u8 轻量可达校验(Range 0-0, 1 请求) + 按 uuid 缓存 300s:
    ok=200/206; dead=403/404/410(源站 UUID 失效/防盗链变化 — 立即明确报错,
    免 ExoPlayer 黑屏 + selfHeal 同址空转); 其他网络错误不拦截(抖动, 播放器自愈)。"""
    c = _MISSAV_PROBE_CACHE.get(uuid)
    if c and time.time() - c[0] < 300:
        return c[1]
    st = "ok"
    try:
        _, code, _ = aggnet.http_get(
            _missav_cdn() + "/%s/playlist.m3u8" % uuid,
            headers={"Range": "bytes=0-0"},
            timeout=6,
            retries=0,
            throttle=False,
        )
        if code in (403, 404, 410):
            st = "dead"
    except Exception:
        pass
    if (
        len(_MISSAV_PROBE_CACHE) > 500
    ):  # 防无界增长(清最旧一半, 与 _HAIJIAO_KEY_PARAM 同策略)
        try:
            ks = sorted(_MISSAV_PROBE_CACHE, key=_MISSAV_PROBE_CACHE.get)
            for kk in ks[: len(ks) // 2]:
                del _MISSAV_PROBE_CACHE[kk]
        except Exception:
            pass
    _MISSAV_PROBE_CACHE[uuid] = (time.time(), st)
    return st


def _missav_uuid_remember(page_url, uuid=None):
    """UUID 按 page_url 记忆(kv `missav_uuid|` 前缀, 7 天有效):
    enrich/play 解析成功时写入 — play_missav 命中则**免抓详情页**(实测 0.5-3s,
    CDN 抖动时 10s+), 直接 probe 拿直链; probe dead 时调用方删键回退详情页
    (UUID 每视频固定, 实测两次独立抓取相同; 失效即删, 无错配风险)。"""
    k = "missav_uuid|" + (page_url or "")
    if uuid:
        try:
            import aggstore

            aggstore.set_kv(k, uuid + "|" + str(int(time.time())))
        except Exception:
            pass
        return uuid
    try:
        import aggstore

        v = (aggstore.get_kv(k, "") or "").strip()
        if not v:
            return None
        u, _, ts = v.partition("|")
        if not u:
            return None
        if ts.isdigit() and int(time.time()) - int(ts) > 7 * 86400:
            return None
        return u
    except Exception:
        return None


def _missav_uuid_forget(page_url):
    try:
        import aggstore

        aggstore.set_kv("missav_uuid|" + (page_url or ""), "")
    except Exception:
        pass


def parse_missav_list(html):
    """missav 列表页解析: 卡片 div.missav_media-thumbnail missav_media-group。
    字段: a[href="/en/{dvd_id}"] / 封面 img data-src cover-t.jpg(懒加载) /
    时长 span(底部右侧 2:57:18) / 标题 a(卡片底部文本, 含 dvd_id 前缀)。"""
    soup = BeautifulSoup(html or "", "html.parser")
    items = []
    for card in soup.select("div.missav_media-thumbnail"):
        a = card.select_one("a[href*='/en/']")
        if not a or not a.get("href"):
            # 【2026-08-23 修复】兜底锚限 /en/ 路径(裸 a[href] 曾抓到站内导航/
            # 外链锚, page_url 变成无关链接)
            a = card.select_one("a[href^='/en/']")
        if not a or not a.get("href"):
            continue
        href = a["href"]
        if not href.startswith("http"):
            href = urljoin(_missav_base(), href)
        # 标题优先取底部 truncate a 文本(完整标题 "FKOS-013 A sugar baby ..."),
        # 缩略图 a 的 alt 只是小写 dvd_id(曾取到 alt 导致标题变 dvd_id)
        t = card.select_one("div.missav_media-truncate a")
        title = (t.get_text(strip=True) if t else "") or (a.get("alt") or "")
        # 【P3-1】空标题不入库: truncate 锚与 alt 双缺失时兜底 href 中 dvd_id
        # (同 papalah/jksole 做法), 仍空则跳过(空标题行污染列表/搜索/打标)
        if not title:
            _m = re.search(r"/en/([a-z0-9-]{2,40})/?$", href)
            title = _m.group(1).upper() if _m else ""
        if not title:
            continue
        img = card.select_one("img")
        cover = ""
        if img:
            cover = img.get("data-src") or img.get("src") or ""
            if cover.startswith("data:"):
                cover = ""
            if not cover:
                # 封面可从 href 中 dvd_id 构造(cover-t.jpg)
                m = re.search(r"/en/([a-z0-9-]{2,40})/?$", href)
                if m:
                    cover = "https://fourhoi.mrstcdn.store/%s/cover-t.jpg" % m.group(1)
        duration = ""
        for span in card.select("span"):
            t = span.get_text(strip=True)
            if re.match(r"^\d{1,3}:\d{2}(:\d{2})?$", t):
                duration = t
                break
        items.append(
            {
                "title": title,
                "views": 0,  # 源站列表无播放量字段
                "duration": duration,
                "cover": cover,
                "page_url": href,
                "tags": "",
                "type": "video",
            }
        )
    # 去重(卡片内同一 dvd_id 出现 2 个 a)
    seen = set()
    out = []
    for it in items:
        key = it["page_url"]
        if key in seen:
            continue
        seen.add(key)
        out.append(it)
    return out


def play_missav(page_url):
    """missav 播放解析: 详情页内嵌 UUID → master m3u8 直链。
    实测(2026-08-14): UUID 两次独立抓取相同(每视频固定), 直链 200 稳定;
    分片 .jpeg 伪装 TS 无签名无防盗链; master m3u8 无签名参数(可 12h 缓存)。
    (2026-08-15 G10 提速): kv UUID 记忆 — 之前 enrich/解析过该视频时直接
    probe 拿直链, 免抓详情页(实测 0.5-3s, CDN 抖动时 10s+)。"""
    cached = _missav_uuid_remember(page_url)
    if cached:
        if _missav_probe(cached) != "dead":
            url = _missav_cdn() + "/%s/playlist.m3u8" % cached
            return {
                "direct_url": url,
                "play_type": "m3u8",
                "videos": [url],
                "error": "",
            }
        _missav_uuid_forget(page_url)  # 记忆失效, 回退详情页取新 UUID
    # 【2026-12-16】详情页偶发 28s 慢窗口(见 notes): 20s 会截断+重试拖更久, 改 30s 单次
    data, code, _ = aggnet.http_get(page_url, timeout=30, retries=0, throttle=False)
    if code != 200 or not data:
        # 【2026-08-26 P2 重打】5xx/403/410 分流精确归因
        if code in (502, 503, 504):
            _msg = "CDN 抖动(可重试): " + str(code) + " — 源站边缘临时不可达"
        elif code in (403, 410):
            _msg = "源站拒绝(可能换域/封 IP, code=" + str(code) + ")"
        elif code == 0:
            _msg = "网络不可达(code=0): 出口黑洞或代理断, 检查 VPN"
        else:
            _msg = "详情页抓取失败(code=" + str(code) + ", 见 play_health)"
        return {"direct_url": "", "play_type": "", "error": _msg}
    h = data.decode("utf-8", "ignore")
    m = _MISSAV_UUID.search(h)
    if not m:
        return {"direct_url": "", "play_type": "", "error": "未找到播放源"}
    if _missav_probe(m.group(0)) == "dead":
        return {
            "direct_url": "",
            "play_type": "",
            "error": "直链失效(源站 UUID/防盗链变化, 请刷新后重试)",
        }
    _missav_uuid_remember(page_url, m.group(0))
    url = _missav_cdn() + "/%s/playlist.m3u8" % m.group(0)
    return {"direct_url": url, "play_type": "m3u8", "videos": [url], "error": ""}


_C.SITES["missav"] = {
    "name": "MissAV",
    # 2026-08-14 破解(完整记录见 docs/sites-notes.md missav 节):
    #   域名现状: missav.ws(CF 人机挑战, urllib/无头浏览器全 403)/
    #   missav.com(已易主指向 Twitter IP)/missav.ai/.to(403)/.icu/.jp(广告停放页)
    #   — **当前唯一可用 = missav.media**(Laravel+Vue SSR, urllib 直连 200);
    #   列表 = /en/{slug} 分区页 + ?page=N 分页(12 卡/页, 实测零重叠),
    #   卡片 div.missav_media-thumbnail(懒加载封面 data-src fourhoi.mrstcdn.store/
    #   {dvd_id}/cover-t.jpg + 时长 span + 标题 a + 预览 video preview.mp4);
    #   详情 = /en/{dvd_id}(或 /cn/ 中文标题); 播放 = 页面内嵌 UUID(正则
    #   [0-9a-f-]{36})→ https://surrit.mrstcdn.store/{uuid}/playlist.m3u8 master
    #   (360p/480p/720p 三码率, #EXT-X-TOKEN 忽略即可; 分片伪装 .jpeg 实为
    #   MPEG-TS 0x47 魔数, 阿里云 OSS eu-central-1, 无签名无防盗链无付费墙,
    #   ExoPlayer 原生可播; 12h 缓存安全); 语言 = zh 无前缀 /{dvd_id}, 其余
    #   /{locale}/{dvd_id}; 分区 = new/release/uncensored-leak/english-subtitle/
    #   today-hot/weekly-hot/monthly-hot/vip(实测全部 200 12 卡);
    #   反爬 = 无 CF(missav.media), 但并发请求会偶发 000/500(CDN 抖动), retries=2;
    #   desc = 详情页 meta description(英文), 中文描述 /cn/ 页面。
    "pages": [
        {"url": "https://missav.media/en/new", "tag": "最新"},
        {"url": "https://missav.media/en/release", "tag": "新发行"},
        {"url": "https://missav.media/en/uncensored-leak", "tag": "无码流出"},
        {"url": "https://missav.media/en/english-subtitle", "tag": "英字"},
        {"url": "https://missav.media/en/today-hot", "tag": "今日热门"},
        {"url": "https://missav.media/en/weekly-hot", "tag": "周热门"},
        {"url": "https://missav.media/en/monthly-hot", "tag": "月热门"},
        {"url": "https://missav.media/en/vip", "tag": "VIP"},
    ],
    "parse": parse_missav_list,
    "play": play_missav,
    "timeout": 20,  # 详情/列表偶发 500/000(CDN 抖动), 20s 覆盖慢窗口
}
