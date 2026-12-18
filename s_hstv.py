# -*- coding: utf-8 -*-
# M2 拆分: 站 [hstv] 专属代码。由 tools 生成; conf 于文件底部注册进 _common.SITES。

from . import _common as _C

import base64
import hashlib
import json
import re
import time
import aggnet

from ._common import (
    _clean_cover,
    _cursor_commit,
    _cursor_next,
    _cursor_reset,
    _full,
    _int_views,
)

# ---------------- hstv(好色TV, 加密 API 纯 Python 直连) ----------------
# 破解(2026-08-13 报告实测, 替代 WebView 渲染+网络捕获):
#   POST https://v2.cdn199.com/js, body={"ip":"0","deviceInfo":{},"app":"hstv.fun",
#     "isStandalone":false,"theLink":"novaluenull","uuid":"novalue","url":"/sevenVideos?page=N&type=X"}
#   → {"r":"U2FsdGVkX1/..."}(CryptoJS OpenSSL 格式: "Salted__" + 8B salt + AES-256-CBC 密文)
#   passphrase="xxx"(API 响应; 本地存储用的是 "xxxxx") — EVP_BytesToKey-MD5 派生(key 32B+iv 16B), PKCS7
#   /sevenVideos?page=N&type=X 列表(24 条/页, 606 页/分区, 11 种 type 全部有效实测);
#   /sevenVideos/{id} 详情 → m3u8s[] 签名直链(200 实测可拉)
_HSTV_API = "https://v2.cdn199.com/js"
_HSTV_API_CACHE = {"ts": 0.0, "val": ""}


def _hstv_endpoint():
    """hstv API 端点(kv 覆盖 > 默认): 域名漂移时 call("kv_set",
    ["hstv_api","https://新域/js"]) 免重编译换域(仿 _qj_base 模式, 2026-08-25
    补齐)。5min memo; 覆盖值须为完整 API 端点(含 /js 路径)。
    命名注意: _hstv_api(url_path) 是既有的"请求+解密"函数, 本 helper 只出端点。"""
    import time as _t

    now = _t.time()
    c = _HSTV_API_CACHE
    if c["val"] and now - c["ts"] < 300:
        return c["val"]
    b = _HSTV_API
    try:
        import aggstore

        v = (aggstore.get_kv("hstv_api", "") or "").strip()
        if v.startswith("http"):
            b = v
    except Exception:
        pass
    c["val"] = b
    c["ts"] = now
    return b


_HSTV_PASS = b"xxx"
# 【2026-08-25 P2 修复】BANNED 持久化到 kv(防 App 杀重启丢 30min 自愈期; 出口 IP 切换后
# 进程重启本应豁免, 但旧实现在内存标志[0]=0 → 立即重探 ban IP 再撞死)
_BAN_KV = "hstv_banned_until"
_BAN_TTL = 1800  # 30min
_FB_KV = "hstv_fb_cool_until"
_FB_TTL = 600  # 10min


def _hstv_ban_get():
    try:
        import aggstore

        v = float(aggstore.get_kv(_BAN_KV, "0") or "0")
        if v > 0 and time.time() - v < _BAN_TTL:
            return v
    except Exception:
        pass
    return 0.0


def _hstv_ban_mark():
    try:
        import aggstore

        aggstore.set_kv(_BAN_KV, str(time.time()))
    except Exception:
        pass


def _hstv_fb_get():
    try:
        import aggstore

        v = float(aggstore.get_kv(_FB_KV, "0") or "0")
        if v > 0 and time.time() - v < _FB_TTL:
            return v
    except Exception:
        pass
    return 0.0


def _hstv_fb_mark():
    try:
        import aggstore

        aggstore.set_kv(_FB_KV, str(time.time()))
    except Exception:
        pass


# 11 种分区(type, 分区名) — 2026-08-13 逐种实测 24 条/页
_HSTV_TYPES = [
    ("recent", "最新"),
    ("hot", "热门"),
    ("91original", "91原创"),
    ("recent_hot", "最近热门"),
    ("hd", "高清"),
    ("10mins", "10分钟+"),
    ("20mins", "20分钟+"),
    ("monthly_hot", "本月热门"),
    ("monthly_fav", "本月收藏"),
    ("monthly_discuss", "本月热议"),
    ("favorites", "收藏"),
]
_HSTV_LIST_JS = (
    "JSON.stringify(Array.from(document.querySelectorAll('a[href*=\"/video/\"]')).map(function(a){"
    "var card=a.closest('.video-card')||a.parentElement;"
    "var img=a.querySelector('img')||(card?card.querySelector('img'):null);"
    "var txt=card?(card.innerText||'').replace(/\\s+/g,' ').trim():'';"
    "var vm=txt.match(/([\\d\\.]+万?)\\s*次播放/);"
    "return {h:a.getAttribute('href'),img:img?img.src:'',t:txt,v:vm?vm[1]:''};}))"
)


def _hstv_evp(passphrase, salt, key_len=32, iv_len=16):
    """OpenSSL EVP_BytesToKey(MD5): D_i = MD5(D_{i-1}+pass+salt), key+iv 拼接
    (2026-08-15: hashlib 为模块级 import, 不再每次调用内联导入)"""
    d = b""
    prev = b""
    while len(d) < key_len + iv_len:
        prev = hashlib.md5(prev + passphrase + salt).digest()
        d += prev
    return d[:key_len], d[key_len : key_len + iv_len]


def _hstv_api(url_path, page=None):
    """hstv 加密 API: POST /js + EVP_BytesToKey/AES-256-CBC 解密(手动 CBC)。
    失败抛异常由调用方处理。
    (2026-08-23 修复) 站方 WAF 新增 Origin/Referer 校验: 缺失时 403 空 body
    (实测 仅补这两头即 200; 与 UA 无关 — desktop UA 本就带)。"""
    url = url_path if page is None else url_path % page
    body = {
        "ip": "0",
        "deviceInfo": {},
        "app": "hstv.fun",
        "isStandalone": False,
        "theLink": "novaluenull",
        "uuid": "novalue",
        "url": url,
    }
    data, code, _ = aggnet.http_post(
        _hstv_endpoint(),
        payload=body,
        timeout=20,
        retries=1,
        headers={"Origin": "https://hstv.fun", "Referer": "https://hstv.fun/"},
    )
    if code != 200 or not data:
        raise RuntimeError("hstv api %s -> %s" % (url, code))
    obj = json.loads(data.decode("utf-8", "ignore"))
    wire = obj.get("r") or ""
    if not wire:
        raise RuntimeError("hstv api %s no r" % url)
    b = base64.b64decode(wire)
    if b[:8] != b"Salted__":
        raise RuntimeError("hstv api %s not salted" % url)
    key, iv = _hstv_evp(_HSTV_PASS, b[8:16])
    # 注意 _woc_aes_dec 签名是 (key, ct, iv), 别传反(曾调反导致解密全错)
    plain = aggnet._woc_aes_dec(key, b[16:], iv)
    return json.loads(plain.decode("utf-8", "ignore"))


def parse_hstv_list(data):
    """hstv 列表(WebView js_expr 提取的 JSON, 仅 API 全失败时兜底)"""
    try:
        cards = json.loads(data) if isinstance(data, str) else (data or [])
    except Exception:
        return []
    items = []
    for c in cards:
        t = (c.get("t") or "").strip()
        # 【2026-08-23 修复】兜底标题曾混入"N次播放"尾缀(js_expr 抓整卡文本),
        # 剥离 views 片段后再入标题(防误打标/重复)
        t = re.sub(r"\s*\d+(?:\.\d+)?[万千]?\s*次播放\s*$", "", t).strip()
        href = (c.get("h") or "").strip()
        if len(t) < 4 or "/video/" not in href:
            continue
        views = _int_views(c.get("v") or "")
        items.append(
            {
                "title": t[:80],
                "views": views,
                "duration": "",
                "cover": c.get("img") or "",
                "page_url": _full(href, "https://hstv.fun"),
                "tags": "好色TV",
                "type": "video",
            }
        )
    return items


def _hstv_items(j, section):
    """hstv API 列表项映射(section=分区名)"""
    out = []
    seen = set()
    for v in j or []:
        vid = v.get("id") or v.get("vId") or ""
        t = (v.get("title") or "").strip()
        if not vid or vid in seen or len(t) < 2:
            continue
        seen.add(vid)
        thumbs = v.get("thumbNails") or []
        cover = thumbs[0] if thumbs else ""
        try:
            views = int(v.get("views") or 0)
        except Exception:
            views = 0
        out.append(
            {
                "site": "hstv",
                "title": t[:80],
                "views": views,
                "duration": v.get("durationStr") or "",
                "cover": _clean_cover(cover),
                "page_url": "https://hstv.fun/video/" + str(vid),
                "type": "video",
                "tags": "好色TV",
                "extra_tags": "好色TV",
                "section": section,
            }
        )
    return out


def _hstv_fetch_list(limit=20, deep=False, start=0, pages_per=2):
    """hstv 列表(加密 API, 替代 WebView):
    分区 type 轮换(11 种) + 页码轮换(非深爬: 第 1 页恒抓 + 深页无界递进, 页数
    随 pages_per(2026-08-14 P2b 新增透传: refresh_all 计划 (3,3) 曾恒 2 页封顶);
    深爬 8 页窗口)。页请求并行 3 路(API 实测 1-1.8s/请求, 8 页串行 ~12s →
    并行 ~4s; 后端为移动 App API, 并发 3 无限流)。API 全失败回退 WebView 渲染
    提取(浏览器内核兜底)。"""
    start = int(start or 0)
    typ = _HSTV_TYPES[start % len(_HSTV_TYPES)]
    if deep:
        # 【2026-08-23 修复】页窗回绕对齐非深分支(每分区页码上限实测 606):
        # 窗口号无界递进越过 76 窗(76×8=608≥606)后全是空页请求(refresh_full
        # 无限轮白耗); 76 窗语义与 _deep_fetch_site 的 cur//len>=76 回绕一致
        p0 = 1 + ((start // len(_HSTV_TYPES)) % 76) * 8
        pages = list(range(p0, p0 + 8))
    else:
        pp = max(1, int(pages_per or 2))
        # 【2026-08-22 修复】页深回绕: 每分区页码上限实测 606 — off 越过后
        # 全是空页请求(refresh_all 特例游标 cur+1 无条件推进, 池底后每轮白耗)
        off = (start // len(_HSTV_TYPES)) % 606
        # 第 1 页恒抓(新帖必抓) + (pages_per-1) 个深页(游标递进, 606 回绕)
        # 【P3-5】生成页码钳制 606: 旧公式 off=605 时 2+off 可达 607 越上限
        # (深页全空请求); dict.fromkeys 防钳制后重复页码重复请求
        pages = [1] + list(
            dict.fromkeys(min(p, 606) for p in range(2 + off, 2 + off + pp - 1))
        )
    # 注: crawlc_hstv_0 游标键被 fetch_list(页码偏移)/deep(同)/持续爬(step×BATCH)
    # 三入口共用且单位不同(已知现状, 不做键位重构 — 各模式窗口重叠由去重吸收)
    out = []
    # cap 至少覆盖全部配置页(每页 24), 否则 limit 小时只抓第 1 页, 页码游标走不动
    cap = max(int(limit or 20), len(pages) * 24)
    _dl0 = aggnet._dl_ts()  # A4: 并行 worker 继承父线程爬取预算

    def _one(pn):
        if aggnet._CRAWL_STOP.is_set():
            return []  # 用户停止: worker 内页前即时退出
        aggnet._set_deadline_ts(_dl0)
        try:
            j = _hstv_api("/sevenVideos?page=%d&type=%s" % (pn, typ[0]))
        except Exception:
            return []
        return _hstv_items(j, typ[1])

    from concurrent.futures import ThreadPoolExecutor

    if aggnet._CRAWL_STOP.is_set():
        return []  # 用户停止: 提交前检查(页请求 1-1.8s/个, 不等整批完成)
    with ThreadPoolExecutor(max_workers=min(3, len(pages))) as ex:
        futs = [ex.submit(_one, pn) for pn in pages]
        for f in futs:
            try:
                it = f.result()
            except Exception:
                it = []
            out.extend(it)
            if len(out) >= cap:
                break
            if aggnet._CRAWL_STOP.is_set():
                break  # 用户停止: 收集循环即时退出(已提交 worker 页间自退)
    out = out[:cap]
    if not out and not _hstv_ban_get() and time.time() - _hstv_fb_get() > 600:
        # API 全失败: WebView 兜底(SPA 渲染提取, 浏览器内核过反爬)
        # 【B4】冷却 600s: 瞬时抖动轮(超时/限流)曾每轮顺序白抓 2 页×10s+桥占用,
        # 抓回的全是已知 page1 内容; ban 标记只在兜底后仍空才置(1528 行语义不变)。
        # 血泪(2026-08-21): API 403 = 站方 ban 当前 IP, WebView 同 IP 必死还白耗。
        _hstv_fb_mark()
        for pn in pages[:2]:
            try:
                # 【双桥】列表抓取兜底 → 慢桥 crawl 池
                html = aggnet.webview_fetch(
                    "https://hstv.fun/?type=%s&page=%d" % (typ[0], pn),
                    10000,
                    _HSTV_LIST_JS,
                    pool="crawl",
                )
                items = parse_hstv_list(html) if html else []
                for it in items:
                    it["site"] = "hstv"
                    it["cover"] = _clean_cover(it.get("cover") or "")
                    it["section"] = typ[1]
                    out.append(it)
            except Exception:
                pass
        if not out:
            _hstv_ban_mark()  # 30 分钟后自动重探(出口恢复即自愈)
    return out


def play_hstv(page_url):
    """播放: 详情 API /sevenVideos/{id} → m3u8s 直链(200 实测);
    多视频检验(2026-08-13): m3u8s 是数组(实测每视频恒 1 元素, 单视频站;
    防御性全量返回, 若有视频含多路/多集不再漏) —
    失败回退 WebView 加载捕获 tm.helloye.com m3u8(原链路)。"""
    m = re.search(r"/video/([^/?#]+)", page_url or "")
    vid = m.group(1) if m else ""
    if vid:
        try:
            j = _hstv_api("/sevenVideos/%s" % vid)
            ms = (j or {}).get("m3u8s") or []
            if ms:
                vs = [u for u in ms if isinstance(u, str) and u.startswith("http")]
                if vs:
                    return {
                        "direct_url": vs[0],
                        "play_type": "m3u8",
                        "videos": vs,
                        "error": "",
                    }
        except Exception:
            pass
    # WebView 捕获兜底(原链路; API 主路径通常已返回, 极少走到)
    html = aggnet.webview_fetch(page_url, 7000, "")
    if not html:
        return {"direct_url": "", "play_type": "", "error": "详情页临时限流(code=403), 请等几秒后重试; 多次失败请换 VPN 节点"}
    if "@@CAPTURED@@" in html:
        u = html.split("@@CAPTURED@@", 1)[1].strip()
        if u.startswith("http"):
            return {"direct_url": u, "play_type": "m3u8", "error": ""}
    # 【2026-08-23 修复】正则以 .m3u8 结尾会丢 query(签名/token 参数), 消费到
    # 引号/空白止(同 18j 写法 [^"'<>\s]*)
    m = re.search(r"https?://[^\"'\s<>]+\.m3u8[^\"'\s<>]*", html)
    if m:
        return {"direct_url": m.group(0), "play_type": "m3u8", "error": ""}
    return {"direct_url": "", "play_type": "", "error": "未找到播放源"}


def _crawl_hstv_loop(stop_after_empty=3, max_pages=0, limit=24):
    """好色TV持续爬: 11 种分区 type 轮换 + 页码无界递进, 每步批量抓 4 页
    (4 个分区同深度页码, 3 路并行 — API 实测 1-1.8s/请求, 原 1 页/步串行
    每轮推进 24 条, 全库 606×11 页需 6666 步; 批量后 1667 步×4 页 ≈ 3-4 倍
    提速), 每分区 606 页全库爬完自动停。游标存 kv(crawlc_hstv_0) — 与
    fetch_list/_deep_fetch_site 统一同键(原 crawlc_hstv_p 独立键), 重启后续爬。
    连续空页计数按批量页数累计(页空即该 type 该深度无内容)。"""
    import time as _t
    import aggnet
    import aggstore
    from concurrent.futures import ThreadPoolExecutor

    BATCH = 4
    step = _cursor_next(
        "hstv", 0, 0
    )  # 游标语义: type×页码平铺游标(crawlc_hstv_0, 基线 0)
    empty_streak = 0
    while not aggnet._CRAWL_STOP.is_set():
        if max_pages and step + BATCH > max_pages:
            break  # 批量页数超限即停(与原逐页 max_pages 语义一致)
        jobs = []
        for k in range(BATCH):
            s = step + k
            typ = _HSTV_TYPES[s % len(_HSTV_TYPES)]
            pn = 1 + s // len(_HSTV_TYPES)
            jobs.append((s, typ, pn))
        aggnet._prog2(cur_section=jobs[0][1][1], cur_page=jobs[0][2], round=1)

        def _one(job):
            s, typ, pn = job
            try:
                aggnet._set_deadline_ts(
                    aggnet._dl_ts()
                )  # A4: 继承父线程预算(通常无, no-op)
                j = _hstv_api("/sevenVideos?page=%d&type=%s" % (pn, typ[0]))
                return _hstv_items(j, typ[1])
            except Exception:
                return []

        with ThreadPoolExecutor(max_workers=min(3, len(jobs))) as ex:
            results = list(ex.map(_one, jobs))
        fetched = sum(len(r) for r in results)
        added = 0
        for items in results:
            if items:
                try:
                    n = aggstore.upsert_videos(items)
                except Exception:
                    n = 0
                added += n
            else:
                empty_streak += 1
        if fetched:
            aggnet._prog2(fetched=fetched, added=added, scanned=len(jobs))
            empty_streak = 0
        else:
            if empty_streak >= stop_after_empty:
                aggnet._prog2(hint="好色TV连续 %d 页空, 本轮暂停" % stop_after_empty)
                break
            _t.sleep(2)
        step += BATCH
        _cursor_commit("hstv", 0, step)  # kv 持久化: 重启后续爬
        # (2026-08-15 修复) 停止条件精确化: 原 jobs[-1](batch 内最深页码)>= 606
        # 即停 — batch 内其余分区可能只到 604/605 页(每分区差 1-3 页 ≈ 24-72 条)
        # 永远爬不到; 改全部 jobs 页码 >= 606 才停, 最后一批保证 11 分区全到 606
        if all(jb[2] >= 606 for jb in jobs):  # 实测每分区页码上限 606
            aggnet._prog2(hint="好色TV 11 个分区页码已爬尽, 自动停止")
            # 【2026-08-23 修复】自停时游标归 0(旧残留深处 step, 下次续爬从
            # 池底空页区起步, 新帖永远爬不到)
            _cursor_reset("hstv", 0, pn=0)  # 游标语义: 11 分区全部爬尽回绕回 0
            break
    aggnet._prog2(
        running=False,
        hint="已停止" if aggnet._CRAWL_STOP.is_set() else "完成",
    )


_C.SITES["hstv"] = {
    "name": "好色TV",
        # 【2026-08-26 爬取优化】显式超时(原 None=默认 8s, 显式化便于按站调优)
        "timeout": 8,
    # 2026-08-13 纯 Python API 破解(POST v2.cdn199.com/js, EVP_BytesToKey-MD5 + AES-256-CBC,
    # passphrase="xxx"): fetch_list 走 _hstv_fetch_list, 不再需要 WebView;
    # pages 11 种 type 即站点分区展示(全部实测有效)
    "pages": [
        {"url": "https://hstv.fun/?type=recent", "tag": "最新"},
        {"url": "https://hstv.fun/?type=hot", "tag": "热门"},
        {"url": "https://hstv.fun/?type=91original", "tag": "91原创"},
        {"url": "https://hstv.fun/?type=recent_hot", "tag": "最近热门"},
        {"url": "https://hstv.fun/?type=hd", "tag": "高清"},
        {"url": "https://hstv.fun/?type=10mins", "tag": "10分钟+"},
        {"url": "https://hstv.fun/?type=20mins", "tag": "20分钟+"},
        {"url": "https://hstv.fun/?type=monthly_hot", "tag": "本月热门"},
        {"url": "https://hstv.fun/?type=monthly_fav", "tag": "本月收藏"},
        {"url": "https://hstv.fun/?type=monthly_discuss", "tag": "本月热议"},
        {"url": "https://hstv.fun/?type=favorites", "tag": "收藏"},
    ],
    "parse": parse_hstv_list,
    "play": play_hstv,
}
