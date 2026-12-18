# -*- coding: utf-8 -*-
# M2 拆分: 站 [yeshex] 专属代码。由 tools 生成; conf 于文件底部注册进 _common.SITES。

from . import _common as _C

import base64
import json
import re
import time
import aggnet
from urllib.parse import urljoin
from bs4 import BeautifulSoup

from ._common import (
    _YH_CDN_CACHE,
    _clean_cover,
    _int_views,
    _is_ad_post,
)

# 【2026-11-26 域名漂移】yeshex.com 已死(全端口 RST)。新入口 yesx.cc 是口令
# 计算器伪装页, JS 里内嵌 8 个 IDN 真实域(solar-lfwh.com / dongsengames.net)+
# 7982~7987 端口轮换。全站结构未变(MacCMS base64 混淆 + player_aaaa), 只需换 base。
# 因此改为: 入口页自动解析候选域 → Range 探测可用者 → kv 缓存; 静态种子兜底,
# 换域无需重编译 APK(kv `yeshex_base` 也可人工覆盖)。
_YESHEX_ENTRY = "https://yesx.cc/"
_YESHEX_PORTS = [7982, 7983, 7984, 7985, 7986, 7987]
_YESHEX_HOSTS = [
    "xn--ac9ktzr3wfu-9q3s449ph96ay54j.solar-lfwh.com",  # 吉星高照
    "xn--kfxts7undp9-yo8qi45wouycvdzd.solar-lfwh.com",  # 晴空万里
    "xn--87dshvk4ac2-j56rt2wu34aoj2h.solar-lfwh.com",  # 福寿双全
    "xn--kz9pg2bqund-798qo14gb1fzp8w.solar-lfwh.com",  # 地久天长
    "xn--y6t5udjfhv4-800r192kmqzfec5c.dongsengames.net",  # 货真价实
    "xn--5dshu32qetk-yo8qv47vuyde91p.dongsengames.net",  # 万象更新
    "xn--6dmp5ay7hvj-lc9qvkg8jbu0a.dongsengames.net",
    "xn--ujq45vt9pnr-hp8t085vm45bqu0d.dongsengames.net",  # 英姿飒爽
]
_YESHEX_BASE = "https://%s:%d" % (_YESHEX_HOSTS[0], _YESHEX_PORTS[0])
# ts=内存 memo 时间; probe_ts=上次联网校验时间(30 分钟一次, 不在列表/播放每次请求前探测)
_YESHEX_BASE_CACHE = {"ts": 0.0, "val": "", "probe_ts": 0.0}
_YESHEX_PROBE_TTL = 1800
_YESHEX_PROBE_MAX = 10  # 单轮发现最多探测 10 个候选(每个 ≤6s, 最坏 ~60s 一次性成本)


def _yeshex_entry_bases():
    """入口页(yesx.cc 计算器) JS 内嵌 `const domains=...` / `const ports=...`
    → 候选 base(按端口轮转排序: 先 7982 全部域, 再 7983...)。取不到返回 []。"""
    hosts, ports = [], []
    try:
        data, code, _ = aggnet.http_get(
            _YESHEX_ENTRY, timeout=6, retries=0, throttle=False
        )
    except Exception:
        data, code = b"", 0
    if code == 200 and data:
        try:
            t = data.decode("utf-8", "ignore")
            dm = re.search(r'const\s+domains\s*=\s*"([^"]*)"', t)
            pm = re.search(r'const\s+ports\s*=\s*"([^"]*)"', t)
            if dm:
                hosts = [h.strip() for h in dm.group(1).split(",") if h.strip()]
            if pm:
                ports = [int(p) for p in re.findall(r"\d{2,5}", pm.group(1))]
        except Exception:
            hosts, ports = [], []
    if not hosts:
        hosts = list(_YESHEX_HOSTS)
    if not ports:
        ports = list(_YESHEX_PORTS)
    out = []
    for p in ports:
        for h in hosts:
            out.append("https://%s:%d" % (h, p))
    return out


def _yeshex_probe(base):
    """base 可用性: 取列表页前 8KB(200 + 混淆脚本/卡片标记)。
    不用整页 530KB — 发现阶段只判"这个域活着且还是夜社模板"。"""
    if not base:
        return False
    try:
        data, code, _ = aggnet.http_get(
            base.rstrip("/") + "/filter/2.html",
            # 必须 identity: 站点整页 gzip, 带 max_bytes 截断拿到的是压缩流, 认不出标记
            headers={"Accept-Encoding": "identity"},
            timeout=6,
            retries=0,
            throttle=False,
            max_bytes=8192,
        )
    except Exception:
        return False
    if code != 200 or not data:
        return False
    # 夜社页头即 `var a="<b64>",b=atob(a)` 混淆层(b=atob 在 8KB 之后, 只能判 var a=)
    return b'var a="' in data or b"module-poster-item" in data


def _yeshex_discover(force=False):
    """联网校验/发现当前可用 base(30 分钟一次): kv 缓存 → 探测 → 入口页候选 →
    静态种子; 成功后写 kv `yeshex_base`(+`yeshex_base_ts`), 全失败返回 ""。
    调用方只在"要发请求前"或"请求已失败"时调, parse/urljoin 走 _yeshex_base() 零网络。"""
    c = _YESHEX_BASE_CACHE
    now = time.time()
    if not force and c["val"] and now - c["probe_ts"] < _YESHEX_PROBE_TTL:
        return c["val"]
    kv_base, kv_ts = "", 0.0
    try:
        import aggstore

        kv_base = (aggstore.get_kv("yeshex_base", "") or "").strip().rstrip("/")
        try:
            kv_ts = float(aggstore.get_kv("yeshex_base_ts", "0") or 0)
        except Exception:
            kv_ts = 0.0
    except Exception:
        pass
    # kv 30 分钟内写过 → 直接信(失败由播放/抓取失败路径 force 重发现兜底)
    if kv_base.startswith("http") and not force and now - kv_ts < _YESHEX_PROBE_TTL:
        c["val"], c["ts"], c["probe_ts"] = kv_base, now, now
        return kv_base
    if kv_base.startswith("http") and _yeshex_probe(kv_base):
        c["val"], c["ts"], c["probe_ts"] = kv_base, now, now
        return kv_base
    tried = {kv_base}
    n = 0
    for b in _yeshex_entry_bases():
        if b in tried:
            continue
        tried.add(b)
        n += 1
        if n > _YESHEX_PROBE_MAX:
            break
        if _yeshex_probe(b):
            c["val"], c["ts"], c["probe_ts"] = b, now, now
            try:
                import aggstore

                aggstore.set_kv("yeshex_base", b)
                aggstore.set_kv("yeshex_base_ts", str(int(now)))
            except Exception:
                pass
            return b
    # 全失败: 仍记 probe_ts(否则离线时每次抓取都重探 10×6s, 拖垮抓取看门狗);
    # 继续用上次已知 base, 请求自然失败由调用方归因
    c["val"] = kv_base or c["val"] or _YESHEX_BASE
    c["ts"] = now
    c["probe_ts"] = now
    return ""


def _yeshex_base():
    """当前 base(纯本地零网络): 内存 memo → kv `yeshex_base` → 静态 _YESHEX_BASE。
    parse/urljoin 用; 可用性探测与发现只在 _yeshex_discover/_yeshex_fix_url 里做。"""
    now = time.time()
    c = _YESHEX_BASE_CACHE
    if c["val"] and now - c["ts"] < 300:  # 5min memo
        return c["val"]
    b = c["val"] or _YESHEX_BASE
    try:
        import aggstore

        v = (aggstore.get_kv("yeshex_base", "") or "").strip()
        if v.startswith("http"):
            b = v.rstrip("/")
    except Exception:
        pass
    c["val"] = b
    c["ts"] = now
    return b


def _yeshex_fix_url(u, base=""):
    """旧域绝对 URL / 站内相对路径 → 当前可用 base(库中 11 万条历史 page_url 是
    旧域 yeshex.com, 逐条重爬前靠此函数就地换域, 不必等 upsert 改写)。
    只改站内页(/play /detail /filter ...), 外链原样返回。"""
    u = (u or "").strip()
    if not u:
        return u
    b = base or _yeshex_discover()
    if not b:
        b = _yeshex_base()
    try:
        from urllib.parse import urlsplit

        sp = urlsplit(u)
        if not sp.scheme:
            return urljoin(b + "/", u)
        if sp.netloc == urlsplit(b).netloc:
            return u
        if re.match(r"^/(play|detail|filter|vod|index\.php)(/|$)", sp.path or ""):
            return b + sp.path + (("?" + sp.query) if sp.query else "")
    except Exception:
        pass
    return u


def _yeshex_decode(html):
    """JS 混淆解码: var a="<b64>",b=atob(a)...document.write(f(e))(与浏览器一致)。
    无混淆时原样返回。"""
    m = re.search(r'var\s+a="([A-Za-z0-9+/=\s]+)",\s*b=atob\(a\)', html, re.DOTALL)
    if not m:
        return html
    try:
        b64 = m.group(1)
        text = base64.b64decode(b64).decode("utf-8", "replace")
        text = text.replace("\\/", "/").replace('\\"', '"').replace("\\\\", "\\")
        text = re.sub(r'^"|"$', "", text)
        text = re.sub(r"\\u([\dA-Fa-f]{4})", lambda mm: chr(int(mm.group(1), 16)), text)
        return text
    except Exception:
        return html


def _yeshex_player(html):
    """播放页提取 player_aaaa JSON(MacCMS 标准, 明文; 容忍结尾 ';' 与空白)。"""
    m = re.search(r"var player_aaaa=(\{[^\n]*?\})\s*;?\s*</script>", html)
    if not m:
        return None
    try:
        p = json.loads(m.group(1))
    except Exception:
        return None
    return p if isinstance(p, dict) else None


def _yh_cdn_ok(url):
    """yeshex CDN 可达性轻量校验(Range 0-0, 1 请求, 快速失败):
    *.epobwsreb383eyq2bi.com 是 Cloudflare WAF 区域白名单 — 受限出口(如 VPN 东京)
    对 CDN 根域/封面/m3u8/分片全部 403「区域访问受限」, 非受限出口/直连 200。
    返回: "ok"(200/206) / "region"(403, 当前出口被 CDN 拒) / "expired"(410, 签名过期
    URL 失效 — 源站轮换了签名, 需重新解析详情页拿新 URL) / "net"(其他失败, 网络抖动)。
    结果按 CDN host 缓存 120s(2026-08-15 深度优化: 多视频同域共享, 同批播放
    只探测 1 次 — 原先每帖 1 次 Range 探测, 连播 N 帖多 N 次无用请求)。
    【2026-08-28】新增 "expired"(410) 状态: 旧逻辑把 410 当 "net" 放行给 ExoPlayer,
    播放器收到 410 Gone 后黑屏 + selfHeal 空转(日志实锤 tm.helloye.com 410)。现在
    410 立即归因「源站签名失效」, play_yeshex 据以触发重新解析。"""
    host = ""
    m = re.match(r"^https?://([^/]+)", url or "")
    if m:
        host = m.group(1)
    if host:
        c = _YH_CDN_CACHE.get(host)
        # 【2026-08-26 P3 修复】按状态分 TTL: ok/net=120s(出口抖动快速重探),
        # region=1800s(与 aggnet._yh_region_blocked 读侧一致 — 原双 TTL 写一处
        # 永不失效/换出口后旧判定残留最长 30 分钟)
        _ttl = 1800 if (c and c[1] == "region") else 120
        if c and time.time() - c[0] < _ttl:
            return c[1]
    try:
        _, code, _ = aggnet.http_get(
            url,
            headers={"Range": "bytes=0-0"},
            timeout=6,
            retries=0,
            throttle=False,
            max_bytes=2048,
        )
        if code == 403:
            st = "region"
        elif code in (200, 206):
            st = "ok"
        elif code == 410:
            # 签名过期: 不缓存(每次都需重新解析拿新签名), 立即回 expired
            return "expired"
        else:
            st = "net"
    except Exception:
        st = "net"
    if host and st != "expired":
        _YH_CDN_CACHE[host] = (time.time(), st)
    return st


def parse_yeshex_list(html):
    """列表解析: a.module-poster-item 卡(仅 /play/ 视频/音频, 过滤 /detail/ 漫画小说)。
    返回 title/cover/duration(集数或时长)/views/section(源站分类)。"""
    html = _yeshex_decode(html)
    soup = BeautifulSoup(html, "html.parser")
    items = []
    seen = set()
    for a in soup.select("a.module-poster-item[href^='/play/']"):
        href = a.get("href") or ""
        m = re.search(r"/play/(\d+)/", href)
        if not m or m.group(1) in seen:
            continue
        seen.add(m.group(1))
        title = a.get("title") or ""
        t2 = a.select_one(".module-poster-item-title")
        if not title and t2:
            title = t2.get_text(strip=True)
        if not title or _is_ad_post(title):
            continue
        cover = ""
        img = a.select_one(".module-item-pic img, img")
        if img:
            cover = (
                img.get("src") or img.get("data-original") or img.get("data-src") or ""
            )
            if cover.startswith("data:"):
                cover = ""
        # 【2026-08-23 修复】协议相对 // 与站点相对 / 封面补全(_clean_cover 会把
        # 非 http 全丢 → 这类封面此前永远空白; 参照 _qj_crawl 做法)
        if cover.startswith("//"):
            cover = "https:" + cover
        elif cover.startswith("/"):
            cover = urljoin(_yeshex_base(), cover)
        cover = _clean_cover(cover)
        duration = ""
        dm = a.select_one(".module-item-cover .time, .time")
        if dm:
            duration = dm.get_text(strip=True)
        views = 0
        info = a.select_one(".module-poster-time-info")
        if info:
            spans = info.find_all("span")
            if spans:
                views = _int_views(spans[-1].get_text(strip=True))
        sec = ""
        tm = a.select_one(".module-item-cover .type, .type")
        if tm:
            sec = tm.get_text(strip=True)
        # 多集剧(2026-08-14 用户: 合集必须进合集栏目): .time 显示 "N集" -> album
        vtype = "video"
        mm = re.search(r"(\d+)\s*集", duration)
        if mm and int(mm.group(1)) > 1:
            vtype = "album"
        items.append(
            {
                "title": title,
                "views": views,
                "duration": duration,
                "cover": cover,
                "page_url": urljoin(_yeshex_base(), href),
                "tags": "",
                "section": sec,
                "type": vtype,
            }
        )
    return items


def play_yeshex(page_url, _html=None):
    """播放解析: 播放页 base64 解码 -> player_aaaa JSON -> url 明文 m3u8 直链。
    多集 = link_next 链式抓取(每集 1 请求, 上限 60 集; 封面 .time "12集" 时全量返回)。
    _html 可选(2026-08-14 性能轮): enrich_detail 已抓过的**原始**(未解码)页 HTML,
    传入则跳过重复抓页(默认 None 走原路径, 行为不变)。"""
    # 【2026-11-26】库中历史 URL 是旧域(yeshex.com 已死, 域名整体漂移): 纯本地换域
    # (不联网); 换域后仍失败才在下方 force 重发现。
    page_url = _yeshex_fix_url(page_url, base=_yeshex_base())
    if _html is None:
        data, code, _ = aggnet.http_get(page_url, throttle=False)
        if code == 200 and data:
            _html = data.decode("utf-8", "ignore")
        else:
            # 【2026-11-25】实测同一 URL: curl/WebView 200, Python http_get 非 200
            # (源站 WAF 按客户端指纹拦截)。回退无头 WebView 取详情页 — 它带真实
            # 浏览器指纹与站点既有 Cookie; 取不到再报错, 不改判据。
            try:
                _wv = aggnet.webview_fetch(page_url, 9000)
            except Exception:
                _wv = ""
            if _wv and "player_aaaa" in _wv:
                _html = _wv
            if not _html:
                # 【2026-11-26】域名再漂移自愈: 强制重发现 → 换域重试一次
                nb = ""
                try:
                    nb = _yeshex_discover(force=True)
                except Exception:
                    nb = ""
                if nb:
                    pu2 = _yeshex_fix_url(page_url, base=nb)
                    if pu2 and pu2 != page_url:
                        d2, c2, _ = aggnet.http_get(pu2, throttle=False)
                        if c2 == 200 and d2:
                            _html = d2.decode("utf-8", "ignore")
                            code = c2
                            page_url = pu2
        if not _html:
            return {"direct_url": "", "play_type": "", "error": "详情页获取失败(code=%s): 请等几秒后重试; 多次失败请换 VPN 节点" % code}
    html = _yeshex_decode(_html)
    pa = _yeshex_player(html)
    if not pa:
        return {"direct_url": "", "play_type": "", "error": "未找到播放源"}
    url = pa.get("url") or ""
    if not url:
        return {"direct_url": "", "play_type": "", "error": "该视频无播放地址"}
    # CDN 区域白名单校验(2026-08-14 用户: 夜社无法播放视频): 播放前轻量校验
    # (Range 0-0, 1 请求) — 受限出口下 403 立即返回明确提示, 不再走 ExoPlayer
    # 黑屏 + selfHeal 空转; 多集同域同出口, 校验首个即可。网络抖动(非 403)
    # 不拦截, 交由 ExoPlayer 重试/selfHeal 兜底。
    chk = _yh_cdn_ok(url)
    if chk == "region":
        return {
            "direct_url": "",
            "play_type": "",
            "error": "视频 CDN 拒绝当前网络出口(区域访问受限): 请关闭 VPN 直连或更换 VPN 出口后重试",
        }
    if chk == "expired":
        # 【2026-08-28】签名过期(410 Gone): 重新抓取详情页解码拿新签名 URL
        # (源站可能已轮换签名; 用户报夜社部分视频黑屏即此因)。重新抓页 + 重解
        # 仍 410 说明源站该视频签名整体失效, 明确提示而非交给播放器黑屏。
        try:
            d2, c2, _ = aggnet.http_get(page_url, throttle=False, timeout=15)
            if c2 == 200 and d2:
                pa2 = _yeshex_player(_yeshex_decode(d2.decode("utf-8", "ignore")))
                if pa2 and pa2.get("url") and pa2["url"] != url:
                    url2 = pa2["url"]
                    if _yh_cdn_ok(url2) in ("ok", "net"):
                        pt = "m3u8" if re.search(r"\.m3u8($|[?&])", url2, re.I) else "mp4"
                        return {
                            "direct_url": url2,
                            "play_type": pt,
                            "videos": [url2],
                            "error": "",
                        }
        except Exception:
            pass
        return {
            "direct_url": "",
            "play_type": "",
            "error": "源站签名已失效(CDN 返回 410), 该视频暂不可播; 可稍后重试或点「在源站打开」",
        }
    videos = [url]
    nxt = pa.get("link_next") or ""
    guard = 0
    # 【2026-08-22 用户: 夜社部分视频黑屏】多集链上每集 host 都过 region 校验
    # (host 级 120s 缓存, 已知 host 零请求)— 曾只查首集, 链后段不同 CDN 子域
    # 的集在受限出口下分片 403 → ExoPlayer 黑屏无提示。
    seen_hosts = set()
    try:
        from urllib.parse import urlparse as _up

        seen_hosts.add(_up(url).netloc)
    except Exception:
        pass
    while nxt and guard < 60:
        guard += 1
        try:
            d2, c2, _ = aggnet.http_get(
                urljoin(_yeshex_base(), nxt), retries=0, throttle=False
            )
        except Exception:
            break
        if c2 != 200 or not d2:
            break
        p2 = _yeshex_player(_yeshex_decode(d2.decode("utf-8", "ignore")))
        if not p2 or not p2.get("url") or p2["url"] in videos:
            break
        u2 = p2["url"]
        try:
            h2 = _up(u2).netloc
            if h2 and h2 not in seen_hosts:
                seen_hosts.add(h2)
                if _yh_cdn_ok(u2) == "region":
                    break  # 该集域受限: 截断链(已取到的集照常可播), 不静默带入死集
        except Exception:
            pass
        videos.append(u2)
        nxt = p2.get("link_next") or ""
    pt = "m3u8" if re.search(r"\.m3u8($|[?&])", videos[0], re.I) else "mp4"
    return {
        "direct_url": videos[0],
        "play_type": pt,
        "videos": videos,
        "error": "",
    }


_C.SITES["yeshex"] = {
    "name": "夜社",
    # 2026-08-14 接入(完整破解见 docs/sites-notes.md yeshex 节):
    # 列表 = /filter/{tid}.html(30 卡/页, 分页 /filter/{tid}/page/{p}.html, 13.7 万+条);
    # 页面 JS base64 混淆(parse 内部 _yeshex_decode); 播放 = player_aaaa JSON 明文
    # m3u8 直链(全站免费, 无付费墙)。
    # 【2026-11-26 域名漂移】yeshex.com 全端口 RST 已死; 入口 yesx.cc(计算器口令页)
    # 内嵌 8 个 IDN 真实域 + 7982~7987 端口。下方 pages 只是静态种子, 实际抓取前由
    # `url_fix`(_yeshex_fix_url) 换到 _yeshex_discover 发现/缓存的可用域 —
    # 换域不再需要重编译 APK; 旧库 11 万条 page_url 播放时同样就地换域。
    # CDN 家族也从 *.epobwsreb383eyq2bi.com 变为 vods3.wztswx5izri7ulks1e.com
    # (2026-11-26 实测 Range 206 可播)。
    # 分区 1/3/7 覆盖子分类(1=动漫 含 8/9/10/32/33, 3=有声 含 15/16/17, 7=同人)
    "pages": [
        {"url": _YESHEX_BASE + "/filter/2.html", "tag": "全部视频"},
        {"url": _YESHEX_BASE + "/filter/13.html", "tag": "AI短剧"},
        {"url": _YESHEX_BASE + "/filter/11.html", "tag": "国产视频"},
        {"url": _YESHEX_BASE + "/filter/12.html", "tag": "日本AV"},
        {"url": _YESHEX_BASE + "/filter/14.html", "tag": "欧美无码"},
        {"url": _YESHEX_BASE + "/filter/35.html", "tag": "韩国BJ"},
        {"url": _YESHEX_BASE + "/filter/1.html", "tag": "动漫"},
        {"url": _YESHEX_BASE + "/filter/7.html", "tag": "同人作品"},
        {"url": _YESHEX_BASE + "/filter/3.html", "tag": "有声"},
    ],
    "parse": parse_yeshex_list,
    "play": play_yeshex,
    "url_fix": _yeshex_fix_url,
    # 2026-08-15 P2a: 慢网络/代理环境每请求实测 3.1s(页面 509KB 混淆层明文传输) —
    # 默认 8s 超时在偶发抖动时整分区 0 条(游标被当空页回绕, 下轮白爬头部);
    # timeout 20 覆盖慢窗口 + _fetch_page 慢站 retries=2(成功率↑)
    "timeout": 20,
}
