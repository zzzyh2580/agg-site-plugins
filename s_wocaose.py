# -*- coding: utf-8 -*-
# M2 拆分: 站 [wocaose] 专属代码。由 tools 生成; conf 于文件底部注册进 _common.SITES。

from . import _common as _C

import json
import re
import threading
import time
import aggnet

from ._common import (
    _clean_cover,
    _cursor_commit,
    _cursor_next,
)

# ---------------- wocaose(卧槽色, 动态域名链 + 全加密 API) ----------------
# 完整破解(2026-08-13, 主路径纯 Python, _wocaose_base 域发现仍走 WebView 兜底):
#   域名链: wocaose.com(253B JS) -> config.php(cloud.web120.org, AES 加密) -> free.url 内容站
#   内容 API(加密请求/响应, aggnet.woc_api): /api/type/getTypeList(12 分区)
#     -> /api/video/getVideoList(列表) -> /api/video/getShowVideo(详情) -> /api/video/getUrl(playurl m3u8)
#   封面: bpic 是 .jpg.aes(base64 文本 + AES-256-CBC, aggnet.img() 自动解密)
#   播放: ts.baobuka.cc/v/.../index.m3u8 明文 HLS 直链(无 key), 长期有效
_WOCAOSE_BASE_CACHE = {"base": "", "ts": 0}
_WOCAOSE_TTL = 600


def _wocaose_base_reset():
    """清空内容域内存缓存(kv 配置由调用方处理); 下次 _wocaose_base 重新发现。
    2026-08-15 维护优化: call("woc_set_base"/"woc_set_cfg_url"/"woc_reset") 换域后调用。"""
    _WOCAOSE_BASE_CACHE["base"] = ""
    _WOCAOSE_BASE_CACHE["ts"] = 0


def _wocaose_base():
    """内容站动态域名, 优先级(2026-08-15 维护优化):
    ①kv woc_base_override — 人工换域(cloud.web120.org/内容域失效时免重编译)
    ②内存缓存 10 分钟
    ③config.php 加密请求发现 → kv woc_base_learned 持久化(重启不白跑)
    ④kv woc_base_learned 兜底 — config.php 死但内容域仍活时直接可用
    ⑤WebView 跳转链(浏览器内核可过 WAF), 原逻辑"""
    now = __import__("time").time()
    try:
        import aggstore as _as0

        ov = _as0.get_kv("woc_base_override", "")
        if ov and ov.startswith("http"):
            return ov.rstrip("/")
    except Exception:
        pass
    if _WOCAOSE_BASE_CACHE["base"] and now - _WOCAOSE_BASE_CACHE["ts"] < _WOCAOSE_TTL:
        return _WOCAOSE_BASE_CACHE["base"]
    base = aggnet.woc_cfg()
    if base:
        _WOCAOSE_BASE_CACHE["base"] = base
        _WOCAOSE_BASE_CACHE["ts"] = now
        try:
            _as0.set_kv("woc_base_learned", base)
        except Exception:
            pass
        return base
    # config.php 失败: kv 学习兜底(内容域可能仍活; 端点死亡时站不白挂)
    try:
        import aggstore as _as1

        learned = _as1.get_kv("woc_base_learned", "")
        if learned and learned.startswith("http"):
            learned = learned.rstrip("/")
            _WOCAOSE_BASE_CACHE["base"] = learned
            _WOCAOSE_BASE_CACHE["ts"] = now
            return learned
    except Exception:
        pass
    js = (
        "(function(){var a=Array.from(document.querySelectorAll('a')).map(function(x){return x.href;});"
        "var nm=a.filter(function(h){return h.indexOf('no1miss')>=0;})[0];"
        "if(nm)return nm;"
        "return a.filter(function(h){return h.indexOf('lovelook')>=0;})[0]||'';})()"
    )
    # 【2026-08-26】pool="crawl" 走慢桥: 域名链学习(12s 级)原占 main 快桥,
    # 会把 wocaose/jvlook 的播放解析顶出唯一槽位
    html = aggnet.webview_fetch("https://wocaose.com/", 12000, js, pool="crawl")
    if isinstance(html, str) and html.startswith("http"):
        _WOCAOSE_BASE_CACHE["base"] = html
        _WOCAOSE_BASE_CACHE["ts"] = now
        return html
    _WOCAOSE_BASE_CACHE["base"] = ""  # 失败清缓存(下次重新走链)
    return ""


_WOCAOSE_LIST_JS = (
    # 站方改版: 卡片无 <a href>(Vue router 点击跳转), 封面是 base64 data: URL;
    # 直接遍历 Vue3 生产实例的 vnode 树, 提取 VideoListItem 组件的 props.item
    # (id/name/number/uncensored/bpic/duration/typeid/tags), 实测 20+ 条完整数据。
    "(function(){"
    "var app=document.querySelector('#app');"
    "if(!app||!app.__vue_app__)return '[]';"
    "var out=[];"
    "function walk(v){"
    "if(!v)return;"
    "try{"
    "if(v.type&&typeof v.type.name==='string'&&v.type.name.indexOf('VideoListItem')>=0&&v.props&&v.props.item){"
    "var it=v.props.item;"
    "if(it&&it.id&&it.name){"
    "out.push({id:it.id,name:it.name,number:it.number||'',uncensored:it.uncensored||0,bpic:it.bpic||'',duration:it.duration||'',typeid:it.typeid||0,tags:Array.isArray(it.tags)?it.tags.join(','):''});"
    "}"
    "}"
    "if(v.subTree)walk(v.subTree);"
    "var ch=v.dynamicChildren||v.children;"
    "if(ch){"
    "if(Array.isArray(ch)){for(var i=0;i<ch.length;i++)walk(ch[i]);}"
    "else walk(ch);"
    "}"
    "}catch(e){}"
    "}"
    "walk(app.__vue_app__._instance.subTree);"
    "return JSON.stringify(out);"
    "})()"
)


def parse_wocaose_list(data):
    """wocaose 列表(WebView js_expr 提取的 JSON 兜底; 主路径走全加密 API)"""
    try:
        cards = json.loads(data) if isinstance(data, str) else (data or [])
    except Exception:
        return []
    items = []
    base = _WOCAOSE_BASE_CACHE.get("base") or "https://wocaose.com/"
    for c in cards:
        t = (c.get("name") or c.get("t") or "").strip()
        if len(t) < 4:
            continue
        vid = c.get("id") or ""
        if not vid:
            href = (c.get("h") or "").strip()
            if href:
                m = re.search(r"/video/(\d+)", href)
                vid = m.group(1) if m else ""
        if not vid:
            continue
        cover = c.get("bpic") or c.get("img") or ""
        duration = c.get("duration") or ""
        grade = ""
        ttags = c.get("tags") or ""
        for g in ("免费", "会员", "精品"):
            if g in t or g in ttags:
                grade = g
                break
        tags = "卧槽色" + (("," + grade) if grade else "")
        items.append(
            {
                "title": t[:80],
                "views": 0,
                "duration": duration,
                "cover": cover,
                "page_url": base.rstrip("/") + "/video/" + str(vid),
                "tags": tags,
                "extra_tags": tags,
                "type": "video",
            }
        )
    return items


def _woc_ep_full(preview):
    """wocaose preview.mp4 -> 同目录 index.m3u8(完整版, 实测 312 分片/10.4 分钟正片,
    预览目录泄露 hash -> 完整 HLS 同目录, 同机制)。
    2026-08-13 实测: 站方改版后所有帖(含会员帖)getUrl 只给 preview, playurl 大多空,
    preview 一律是 https://ts.baobuka.cc/v/{d}/{i}/{r}/{hash}[/{ep}]/preview.mp4,
    同目录 index.m3u8 = 完整正片(分片时长总和 == 列表 duration, 无签名/无 token)。"""
    if not (isinstance(preview, str) and preview.startswith("http")):
        return ""
    base = preview.split("?", 1)[0].split("#", 1)[0]
    if base.endswith("preview.mp4"):
        return base[: -len("preview.mp4")] + "index.m3u8"
    return base if base.endswith(".m3u8") else ""


def _woc_geturl_videos(d0):
    """wocaose getUrl data[0] -> 全部可播放视频(多视频检验, 2026-08-13 实测):
    ①playurl 明文 HLS(可能多路, 数组; 含 word.xuanweishizx.com M3u8Hash 加密跳转)
    ②episodes[] 多集(AI短剧 2-14 集, 每集 ep.urls 或 ep.preview 同目录 index.m3u8 完整版)
    ③单视频 preview -> 同目录 index.m3u8(实测完整正片, 分片时长和 == duration)
    ④downurl 兜底(实测全空, 防御: 个别帖可能给 mp4 下载直链)。
    会员/付费帖与免费帖 API 结构完全一致(游客即返回 preview 直链, 无登录墙),
    返回去重数组, 无则 []。"""
    videos = []
    pu = d0.get("playurl") or ""
    if isinstance(pu, str):
        pu = [pu]
    cands = [u for u in pu or [] if isinstance(u, str) and u.startswith("http")]
    # 优先 ts.baobuka.cc 明文 HLS(无 key 长期有效, 原逻辑保序)
    cands.sort(key=lambda u: 0 if "baobuka" in u else 1)
    for u in cands:
        if u not in videos:
            videos.append(u)
    eps = d0.get("episodes")
    if isinstance(eps, list) and eps:
        for e in eps:
            if not isinstance(e, dict):
                continue
            urls = e.get("urls") or []
            if isinstance(urls, str):
                urls = [urls]
            got = False
            for u in urls:
                if isinstance(u, str) and u.startswith("http"):
                    if u not in videos:
                        videos.append(u)
                    got = True
            if not got:
                full = _woc_ep_full(e.get("preview") or "")
                if full and full not in videos:
                    videos.append(full)
                elif not full and e.get("downurl"):
                    durl = e.get("downurl")
                    if (
                        isinstance(durl, str)
                        and durl.startswith("http")
                        and durl not in videos
                    ):
                        videos.append(durl)
        if videos:
            return videos
    full = _woc_ep_full(d0.get("preview") or "")
    if full and full not in videos:
        videos.append(full)
    if not videos:
        durl = d0.get("downurl") or ""
        if isinstance(durl, str) and durl.startswith("http"):
            videos.append(durl)
    return videos


def _woc_derive_m3u8(bpic):
    """卧槽色封面 .jpg.aes -> 视频完整版 m3u8 直链(免 getUrl 调用)。
    封面路径 /preview/b/{h0}/{h1}/{h2}/{hash}.jpg.aes(b=桶前缀常量,
    h0h1h2=hash 前 3 字符), 视频 /v/{h0}/{h1}/{h2}/{hash}/index.m3u8。
    实测(2026-08-14) 6/6 与 getUrl preview 同目录, 4/4 HTTP 200 + #EXTM3U 完整播放列表。
    注意(2026-08-14 深度优化实测): **AI短剧多集成员(episodes 子目录 001-004/)派生必 404**,
    派生仅作 getUrl 失败的回退, 且回退后必须 HEAD 验证(404 丢弃, 不污染 pairs)。"""
    if not isinstance(bpic, str) or not bpic:
        return ""
    m = re.search(
        r"/preview/[0-9a-fA-F]/([0-9a-fA-F])/([0-9a-fA-F])/([0-9a-fA-F])/([0-9a-fA-F]{32})\.jpg\.aes$",
        bpic.split("?", 1)[0],
    )
    if not m:
        return ""
    h0, h1, h2, h = m.group(1), m.group(2), m.group(3), m.group(4).lower()
    return "https://ts.baobuka.cc/v/%s/%s/%s/%s/index.m3u8" % (h0, h1, h2, h)


# 缓存键(读兼容旧格式): 旧版 woc_topic_{tid}_v 是纯 URL 字符串列表(无 c 封面),
# 新版是 [{"u","c"}] dict 列表。旧格式读回时封面全空 -> 视为"无封面缓存"强制重抓一次
# (2026-08-14 深度优化: 曾导致已入库专题 videocovers 全空, 分集封面全部用主封面占位)。
# 另有单测残留假缓存(mock: https://u/1.m3u8 / https://b/1.jpg.aes)会命中真实专题
# (专题 id=1/2 真实存在!) -> URL 必须 baobuka 域且 .m3u8, 否则视为脏缓存删除重抓。
def _woc_topic_cache_read(tid):
    """读专题视频缓存, 返回 [{"u","c"}] 或 None(无/旧格式/mock 脏数据)。
    旧格式/脏数据返回 None 并删除缓存键, 由调用方重抓写新格式。"""
    import aggstore as _as

    try:
        raw = _as.get_kv("woc_topic_%d_v" % tid, "")
        if not raw:
            return None
        ts, n, payload = raw.split("|", 2)
        if time.time() - float(ts) >= 86400:
            return None
        jv = json.loads(payload)
        if not isinstance(jv, list) or not jv:
            return None
        pairs = []
        for it in jv:
            if isinstance(it, dict):
                u = it.get("u") or ""
                c = it.get("c") or ""
            elif isinstance(it, str):
                u = it
                c = ""
            else:
                continue
            # mock 脏数据防护: URL 必须是 baobuka 域的 m3u8(单测假缓存 https://u/1.m3u8 会污染真实专题)
            if not (u.startswith("http") and "baobuka" in u and u.endswith(".m3u8")):
                try:
                    _as.set_kv("woc_topic_%d_v" % tid, "")  # 脏缓存删除, 重抓
                except Exception:
                    pass
                return None
            pairs.append({"u": u, "c": c})
        if not pairs:
            return None
        if isinstance(jv[0], dict):
            return pairs  # 新格式(带封面)
        # 旧格式(纯 URL): 有 URL 无封面 -> 删除缓存强制重抓一次(补齐 c)
        try:
            _as.set_kv("woc_topic_%d_v" % tid, "")
        except Exception:
            pass
        return None
    except Exception:
        try:
            _as.set_kv("woc_topic_%d_v" % tid, "")
        except Exception:
            pass
        return None


def _woc_topic_pairs(base, tid, cap=1200):
    """专题全部视频 (url, cover) 对: 分页拉取成员 + 并行 getUrl 精确解析
    (getVideoListByTopicId 每页 30 条, episodes 多集/AI短剧子目录路径), 每 URL
    附成员封面 bpic(.jpg.aes, img() 自动解密)。返回 [{"u": m3u8直链, "c": 封面}];
    失败返回 []。kv 缓存 24h(_woc_topic_cache_read 兼容旧格式/mock 脏数据)。"""
    import aggstore as _as

    tid = int(tid)
    cached = _woc_topic_cache_read(tid)
    if cached:
        return cached
    from concurrent.futures import ThreadPoolExecutor

    # 成员分页(2026-08-15 P2a 提速): 旧实现串行翻页(大专题 701 视频 = 24 页 × 0.3s ≈ 7s
    # 白等); 现首页拿 totalCount 后剩余页 8 线程并行(约 1s)。totalCount 缺失时
    # 回退串行翻到空页(防御源站字段变化)。
    _dl0 = aggnet._dl_ts()  # A4: 并行 worker 继承父线程爬取预算

    def _page_members(pg):
        aggnet._set_deadline_ts(_dl0)
        try:
            r = aggnet.woc_api(
                base,
                "/api/topic/getVideoListByTopicId",
                {"id": tid, "page": pg, "itemsPerPage": 30},
                throttle=False,
            )
        except Exception:
            return None, 0
        d = r.get("data") or {}
        lst = d.get("videos") or []
        try:
            total = int(d.get("totalCount") or 0)
        except Exception:
            total = 0
        return lst, total

    first, total = _page_members(1)
    if not first:
        return []
    members = list(first)
    npages = 0
    if total:
        npages = min(50, (total + 29) // 30)
    # 【2026-08-23 清理】旧"len(members)<30 and npages<=1 时重算 npages"分支是
    # 同公式 no-op(total 未变), 已删
    # (2026-08-15 深度优化) cap 截断成员分页: cap < total 时只翻需要的页
    # (旧实现 cap=30 也翻全部页 — 大专题 10+ 页成员分页白耗, 解析还跑满全部成员)
    if cap and cap < total:
        npages = min(npages, max(1, (cap + 29) // 30))
    if npages > 1:
        with ThreadPoolExecutor(max_workers=8) as ex:
            futs = [ex.submit(_page_members, p) for p in range(2, npages + 1)]
            for f in futs:
                try:
                    lst2, _ = f.result()
                    if lst2:
                        members.extend(lst2)
                except Exception:
                    pass
    elif not total:
        # totalCount 缺失: 串行兜底翻页直到空页
        page = 2
        while page <= 50:
            lst2, _ = _page_members(page)
            if not lst2:
                break
            members.extend(lst2)
            if len(lst2) < 30:
                break
            page += 1
    if not members:
        return []
    pairs = []
    seen = set()
    lock = threading.Lock()
    # (2026-08-15 深度优化) 子目录型专题学习: AI短剧多集成员(episodes 001-004/ 子目录)
    # 的 bpic 派生必 404 — 已学习专题直接 getUrl(免每成员一次 404 HEAD 白耗);
    # 单视频成员专题(绝大多数)derive+HEAD 即得完整版 index.m3u8(免 getUrl POST,
    # 实测 HEAD 0.2-0.4s/CDN 快, 大专题 281 成员: 281 POST → 281 HEAD, 服务端负载大减)。
    try:
        multiep = _as.get_kv("woc_topic_multiep_%d" % tid, "") == "1"
    except Exception:
        multiep = False
    stat = {"derive_fail": 0, "ep_seen": False}  # 学习信号(线程安全: 仅在锁内改读)
    _dl0 = aggnet._dl_ts()  # A4: 并行 worker 继承父线程爬取预算

    def _add(u, c):
        if u and u not in seen and len(pairs) < cap:
            seen.add(u)
            pairs.append({"u": u, "c": c or ""})

    def _url_ok(u):
        """派生 m3u8 快速可达性验证(baobuka CDN 快, 3s 超时; 404 丢弃防污染)。
        2026-08-15 深度优化: HEAD 经 aggnet.http_get(长连接池+UA+并发信号量) —
        原裸 urllib 每次新建 TCP+TLS 连接且 GET 下载整份 40KB 播放列表
        (27 成员 ≈ 4.4s); HEAD 无 body + 池化复用, 校验 27 成员 ~0.5s。"""
        try:
            _, code, _ = aggnet.http_get(
                u, timeout=3, retries=0, throttle=False, method="HEAD"
            )
            return code in (200, 206)
        except Exception:
            return False

    def _resolve(v):
        if aggnet._CRAWL_STOP.is_set():
            return  # 用户停止: worker 内立即退出(701 成员专题曾 20-60s 无响应)
        aggnet._set_deadline_ts(_dl0)
        bpic = v.get("bpic") or ""
        # derive-first(2026-08-15 深度优化): 单视频成员(绝大多数)封面 hash 目录
        # 就是视频目录, derive 直链 HEAD 200 即完整版(与 getUrl preview 同目录,
        # 实测一致); AI短剧子目录成员(已学习/HEAD 404)走 getUrl 全量。
        if not multiep:
            u = _woc_derive_m3u8(bpic)
            if u:
                if _url_ok(u):
                    with lock:
                        _add(u, bpic)
                    return
                with lock:
                    stat["derive_fail"] += 1
        try:
            gu = aggnet.woc_api(
                base, "/api/video/getUrl", {"id": v.get("id")}, throttle=False
            )
            gd = gu.get("data") or []
            if isinstance(gd, list) and gd:
                gd = gd[0]
            got = _woc_geturl_videos(gd) if isinstance(gd, dict) else []
            if got:
                with lock:
                    for u in got:
                        _add(u, bpic)
                    # episodes 多集(AI短剧)出现 = 子目录型专题, 学习标记
                    if isinstance(gd, dict) and gd.get("episodes"):
                        stat["ep_seen"] = True
                return
        except Exception:
            pass
        # getUrl 失败: bpic 派生回退(单视频帖路径无子目录, 派生直链即可)。
        # 2026-08-14 实测: 派生 URL 在 AI短剧子目录成员(episodes 001-004/)上必 404,
        # 必须 HEAD 验证, 404 丢弃(否则入库死链, 播放失败用户再反馈"合集打不开")
        u = _woc_derive_m3u8(bpic)
        if u and _url_ok(u):
            with lock:
                _add(u, bpic)

    # 2026-08-15 P2a 提速: 8→12 线程(首次专题解析实测 1026 请求/45.5s, API 无 429;
    # 大专题 701 成员 8 线程 = 88 批串行网络等待, 12 线程峰值并发仍受 _SEM 16 上限)
    with ThreadPoolExecutor(max_workers=12) as ex:
        for v in members:
            if aggnet._CRAWL_STOP.is_set():
                break  # 用户停止: 提交循环即时退出(已提交 worker 开头自退)
            ex.submit(_resolve, v)
    # 【P3-15】用户停止中断的半程结果不写 24h kv 缓存(残缺集合被缓存后,
    # 下轮命中缓存永久缺失被中断页的成员); 本次结果照常返回供调用方使用
    if pairs and not aggnet._CRAWL_STOP.is_set():
        try:
            _as.set_kv(
                "woc_topic_%d_v" % tid,
                "%.0f|%d|%s" % (time.time(), len(pairs), json.dumps(pairs)),
            )
            # 学习落 kv: 派生 404 成员 > 2 或出现 episodes → 子目录型专题,
            # 下次冷解析(24h 缓存过期)直接 getUrl, 不再为每成员白发 404 HEAD
            if stat["ep_seen"] or stat["derive_fail"] > 2:
                _as.set_kv("woc_topic_multiep_%d" % tid, "1")
        except Exception:
            pass
    return pairs


def _woc_topic_videos(base, tid, cap=1200):
    """专题全部视频 m3u8 直链(原语义, 供 play_wocaose 选集)。"""
    return [p["u"] for p in _woc_topic_pairs(base, tid, cap)]


def _woc_topic_covers(base, tid, cap=1200):
    """专题分集封面(与 _woc_topic_videos 顺序对齐, .jpg.aes 由 img() 解密)。"""
    return [p.get("c") or "" for p in _woc_topic_pairs(base, tid, cap)]


def _woc_topics_cached(base):
    """卧槽色专题列表(getTopicList 全部分页), kv 缓存 30 分钟(专题列表极少变化,
    避免每轮 fetch_list 重复 7 次 API 调用 — 爬取循环 605 步 × 7 次 = 白耗流量)。"""
    import aggstore as _as

    try:
        ts = int(_as.get_kv("woc_topics_ts_" + base, "0") or 0)
        if time.time() - ts < 1800:
            cached = _as.get_kv("woc_topics_json_" + base, "")
            if cached:
                try:
                    return json.loads(cached)
                except Exception:
                    pass
    except Exception:
        pass
    topics = []
    try:
        # 2026-08-15 P2a 提速: 冷启动(缓存过期)时 7 页串行 ≈ 7×0.4s 白等 —
        # 首页拿 totalCount 后剩余页并行(4 线程), 3s → ~1s; totalCount 缺失回退串行
        from concurrent.futures import ThreadPoolExecutor

        def _pg(pn):
            try:
                r = aggnet.woc_api(
                    base, "/api/topic/getTopicList", {"page": pn, "itemsPerPage": 20}
                )
            except Exception:
                return None, 0
            d = r.get("data") or {}
            lst = d.get("list") or []
            try:
                total = int(d.get("totalCount") or 0)
            except Exception:
                total = 0
            return lst, total

        first, total = _pg(1)
        if first:
            topics.extend(first)
            npages = min(29, (total + 19) // 20) if total else 0
            if npages > 1:
                with ThreadPoolExecutor(max_workers=4) as ex:
                    futs = [ex.submit(_pg, p) for p in range(2, npages + 1)]
                    for f in futs:
                        try:
                            lst, _ = f.result()
                            if lst:
                                topics.extend(lst)
                        except Exception:
                            pass
            elif not total:
                pn = 2
                while pn <= 29:
                    lst, _ = _pg(pn)
                    if not lst:
                        break
                    topics.extend(lst)
                    if len(lst) < 20:
                        break
                    pn += 1
    except Exception:
        topics = []
    if topics:
        try:
            _as.set_kv(
                "woc_topics_json_" + base, json.dumps(topics, ensure_ascii=False)
            )
            _as.set_kv("woc_topics_ts_" + base, str(int(time.time())))
        except Exception:
            pass
    return topics


def _woc_cache_has_covers(tid):
    """专题缓存是否已带封面(新格式 dict 且有非空 c) — 已全量入库但旧缓存无封面时,
    跳过逻辑必须放行重抓(否则 videocovers 永不补齐, 分集封面永远主封面占位)。"""
    import aggstore as _as

    try:
        raw = _as.get_kv("woc_topic_%d_v" % tid, "")
        if not raw:
            return False
        ts, n, payload = raw.split("|", 2)
        if time.time() - float(ts) >= 86400:
            return False
        jv = json.loads(payload)
        if isinstance(jv, list) and jv and isinstance(jv[0], dict):
            return any((x.get("c") or "") for x in jv)
        return False
    except Exception:
        return False


def _woc_db_has_covers(purl):
    """库中该专题条目 images.videocovers 是否已有非空封面 —
    存量专题(旧格式缓存期入库, videocovers=[])已全量时跳过逻辑也会放行一次重抓补齐。"""
    try:
        import aggstore as _as

        vid = _as.find_by_url("wocaose", purl)
        if vid:
            v = _as.get_video(vid) or {}
            return bool(v.get("videocovers"))
        return False
    except Exception:
        return False


def _woc_fetch_topics(base, limit, deep=False, start=0):
    """卧槽色专题抓取: 专题列表(30min 缓存) -> 每个专题拉全部视频 -> album 条目。
    返回 [album 条目, ...]; 失败返回 []。
    专题数量 138 个(含 videos_count 2-390), 全部作为合集入库:
    page_url = {base}/topic/{id}(与 /video/{id} 普通帖不冲突, 去重独立);
    images.videos = 全量派生 m3u8(选集可播全部集)。
    已全量入库的专题(vcount == videos_count)不再重复拉视频(爬取循环防轰炸);
    已全量但缓存无封面(旧格式)的专题仍重抓一次补齐 videocovers。
    【2026-08-14 深度优化】
    ① 每专题解析完成立即 upsert(曾收集完才返回统一 upsert — refresh_full 无限轮
       中途停止/退出时缓存已写但库没有, 42 个缓存 vs 12 条入库实锤);
    ② 每轮量 12/46(原 6/30, 138 个专题非深爬 12 轮/深爬 3 轮全覆盖);
    ③ 专题间并行 2→4 路(每专题内 8 线程, 峰值 32 并发, 实测 API 无压力)。"""
    from concurrent.futures import ThreadPoolExecutor

    import aggstore as _as

    topics = _woc_topics_cached(base)
    if not topics:
        return []
    # 轮换窗口: 每轮处理 start 起的 N 个专题(游标式推进, 不重扫已处理)
    # 【2026-08-23】非深 12→6 个/轮: 剖析实测冷库 12 专题 = 47.7s(237 API 调用)
    # 是 refresh_all 尾部延迟主源; 已入 bg_lane 异步化, 再减半单轮负载与源站压力
    # (138 个约 23 轮覆盖, 后台车道无感); 深爬 46 不变
    n = 6 if not deep else 46
    if len(topics) <= n:
        win = topics
    else:
        s0 = (int(start) or 0) * n % len(topics)
        win = topics[s0 : s0 + n]
        if len(win) < n:  # 环形补足(窗口跨尾部)
            win += topics[: n - len(win)]
    out = []
    # 专题并行解析(2026-08-14 提速): 每个专题内部已是 8 线程 getUrl 并行,
    # 专题间串行曾致首轮 6 个未缓存专题 ≈ 6×20s = 2 分钟阻塞整轮 refresh;
    # 专题间 4 路并发(每路内 8 线程, 峰值 32 并发, 全加密 API 实测无压力),
    # 首轮全量解析时间再减半; kv 24h 缓存/vcount 跳过照常生效。
    # 2026-08-15 P2a: 4→6 路(实测首次解析 45.5s/1026 请求无 429, 峰值 72 并发仍 < _SEM*N)
    lock = threading.Lock()
    _dl0 = aggnet._dl_ts()  # A4: 专题 worker 继承父线程爬取预算

    def _resolve_topic(tp):
        if aggnet._CRAWL_STOP.is_set():
            return None  # 用户停止: 专题 worker 内立即退出(每专题 8-20s 拉视频)
        aggnet._set_deadline_ts(_dl0)
        tid = tp.get("id")
        name = (tp.get("name") or "").strip()
        if not tid or not name:
            return None
        want = int(tp.get("videos_count") or 0)
        purl = base.rstrip("/") + "/topic/" + str(tid)
        # 已全量入库: 只回传元数据(upsert 保持字段), 不重复拉视频;
        # 已全量但缓存无封面(旧格式)/库里无 videocovers(存量旧数据): 放行重抓一次补齐
        try:
            oldv = _as.vcount_of("wocaose", purl)
            if (
                oldv >= want
                and want > 0
                and _woc_cache_has_covers(tid)
                and _woc_db_has_covers(purl)
            ):
                return None
        except Exception:
            pass
        # 【2026-08-26 P2 修复】单次解析取 u+c 两列(原 videos/covers 各调一次
        # _woc_topic_pairs — kv 缓存失效时双倍解析风暴 45s/千请求; stop 中断时
        # 第二次照样发分页请求白耗流量)
        _pairs = _woc_topic_pairs(base, tid)
        vs = [p["u"] for p in _pairs]
        if not vs:
            return None
        vcs = [p.get("c") or "" for p in _pairs]
        pic = tp.get("pic") or ""
        des = (tp.get("des") or "").strip()
        item = {
            "site": "wocaose",
            "title": name[:80],
            "views": 0,
            "duration": "",
            "cover": _clean_cover(pic),
            "page_url": purl,
            "tags": "卧槽色,专题",
            "extra_tags": "卧槽色,专题",
            "section": "专题",
            "type": "album",
            "vcount": len(vs),
            # videocovers: 成员 bpic 封面(与 enrich 写入同构, 防列表期 upsert 覆盖擦除)
            "images": {
                "videos": vs,
                "imgs": [],
                "videocovers": vcs,
            },
            "desc": des[:2000],
        }
        # 每专题解析完成立即入库(防中途停止丢数据; 调用方二次 upsert 幂等)
        try:
            _as.upsert_videos([item])
        except Exception:
            pass
        return item

    # 2026-08-15 P2a: 专题间 4→6 路(首次解析提速; 内部已 12 线程, 峰值 72 并发,
    # 实测 API 无 429; _SEM 16 全局兜底不失控)
    with ThreadPoolExecutor(max_workers=6) as ex:
        futs = [ex.submit(_resolve_topic, tp) for tp in win]
        for f in futs:
            if aggnet._CRAWL_STOP.is_set():
                break  # 用户停止: 收集循环即时退出(已提交 worker 开头自退)
            try:
                r = f.result()
                if r:
                    with lock:
                        out.append(r)
            except Exception:
                pass
    return out


def play_wocaose(page_url):
    """播放: 全加密 API getUrl —
    ①playurl(明文 HLS) ②episodes[] 多集(AI短剧, 每集 preview 同目录 index.m3u8 完整版)
    ③单视频 preview → 同目录 index.m3u8(实测完整正片, 分片时长和 == duration)。
    会员/付费帖与免费帖结构一致(2026-08-13 实测: 游客 getUrl 即给 preview 直链,
    无会员拦截 — 所谓"会员墙"仅存在于网页播放器 UI 层, App 直连 API 完全绕过)。
    全部提取返回 videos 数组(与 51cg1/mrds 多视频模式一致), 播放缓存含全量。
    【专题(2026-08-14)】/topic/{id} URL: 全部视频由 bpic 派生(免 getUrl),
    返回 videos 数组(选集可播全部集)。
    失败回退 WebView 详情页提取(浏览器内核兜底)。"""
    mt = re.search(r"/topic/(\d+)", page_url or "")
    if mt:
        base = _wocaose_base()
        if base:
            vs = _woc_topic_videos(base, int(mt.group(1)))
            if vs:
                return {
                    "direct_url": vs[0],
                    "play_type": "m3u8",
                    "videos": vs,
                    "error": "",
                }
        return {
            "direct_url": "",
            "play_type": "",
            "error": "专题视频获取失败(内容域不可达, 检查网络/VPN)",
        }
    m = re.search(r"/video/(\d+)", page_url or "")
    if m:
        base = _wocaose_base()
        if base:
            try:
                # G7 提速: throttle=False — 播放解析最高优先级, 不被列表/专题
                # 请求的 per-host 间隔排队(实测 play_wocaose 0.4s, 排队时最坏 +0.25s/前序)
                r = aggnet.woc_api(
                    base,
                    "/api/video/getUrl",
                    {"id": int(m.group(1))},
                    throttle=False,
                )
                u = r.get("data") or []
                if isinstance(u, list) and u:
                    u = u[0]
                if isinstance(u, dict):
                    videos = _woc_geturl_videos(u)
                    if videos:
                        ptype = (
                            "m3u8"
                            if ".m3u8" in videos[0]
                            else ("mp4" if ".mp4" in videos[0] else "m3u8")
                        )
                        return {
                            "direct_url": videos[0],
                            "play_type": ptype,
                            "videos": videos,
                            "error": "",
                        }
            except Exception:
                pass
    html = aggnet.webview_fetch(page_url, 9000, "")
    if not html:
        return {"direct_url": "", "play_type": "", "error": "详情页临时限流(code=403), 请等几秒后重试; 多次失败请换 VPN 节点"}
    m = re.search(r"https?://[^\"'\s<>]+baobuka[^\"'\s<>]*m3u8[^\"'\s<>]*", html)
    if not m:
        m = re.search(r"https?://[^\"'\s<>]+\.m3u8[^\"'\s<>]*", html)
    if m:
        return {"direct_url": m.group(0), "play_type": "m3u8", "error": ""}
    return {
        "direct_url": "",
        "play_type": "",
        "error": "未找到播放源(可能为图集帖或需 WebView 登录)",
    }


def _wocaose_fetch_list(limit=20, deep=False, start=0):
    """wocaose 列表(全加密 API): getVideoList 分页抓取。
    (2026-08-13 实测关键: 服务端**忽略 typeid** — 所有分区返回同一全局列表
    (totalCount 全为 18158, 首条相同), 分区轮换无意义;
    真正的增量来源是 **page 参数**(实测 page2/3 与 page1 基本零重叠,
    单分区 totalCount 1.8 万))。
    start=页码轮换偏移: 非 deep 每轮 5 个新页(第 1 页恒抓保新帖, 2026-08-15 由
    3 页提速到 5 页 — 606 页池 202→101 轮爬完); deep 深爬 8 页窗口平移。"""
    base = _wocaose_base()
    if not base:
        return []
    try:
        # 分区列表 kv 缓存 30 分钟(12 个分区极少变化 — 每轮 refresh_all 白发 1 请求)
        # 2026-08-14 二次审查修复: 缓存键含 base(后端 free.url 域名切换时自动失效,
        # 避免旧域分区表套用新域列表)
        import aggstore as _as2

        wts = int(_as2.get_kv("woc_types_ts_" + base, "0") or 0)
        wj = (
            _as2.get_kv("woc_types_json_" + base, "")
            if time.time() - wts < 1800
            else ""
        )
        if wj:
            types = json.loads(wj)
        else:
            r = aggnet.woc_api(base, "/api/type/getTypeList", {"get": "config"})
            types = r.get("data") or []
            if types:
                _as2.set_kv(
                    "woc_types_json_" + base, json.dumps(types, ensure_ascii=False)
                )
                _as2.set_kv("woc_types_ts_" + base, str(int(time.time())))
    except Exception:
        types = []
    # 免费试看(4)优先作 section 名(分区名实际无区分度, 取第一个)
    types = sorted(types, key=lambda t: (t.get("id") != 4, t.get("id") or 0))
    sec_name = (types[0].get("typename") if types else "") or "免费试看"
    # 视频自身 typeid -> 分区名映射(服务端忽略列表 typeid 参数, 但视频自身分区有效:
    # typeid=4 免费试看(游客内容), 其余 2/3/5/6/7/8/9/10/11/12/13 为会员/付费内容分区,
    # 用自身分区名做 section, 站点页分区 chips 可区分会员帖)
    sec_by_type = {
        t.get("id"): (t.get("typename") or "")
        for t in types
        if t.get("id") and t.get("typename")
    }
    # (2026-08-13 实测: 服务端支持翻到 606 页全库 18158 条, 页间零重叠;
    #  旧实现 start%6 / 固定 1-8 页把可寻址空间锁死在 1-8 页(240 条, 1.3%) -> 数量不增根因)
    if deep:
        p0 = 1 + (int(start) or 0) * 8  # deep 窗口无界平移: 每轮 8 页(1-8, 9-16, …)
        pages = list(range(p0, min(p0 + 8, 607)))  # clamp 到 606 页上限(防空页请求)
    else:
        # (2026-08-15 深度优化) 每轮 5 个新页(原 3 — 606 页池 202→101 轮爬完):
        # 第 1 页恒抓(新帖必收) + 无界轮换深页(逐轮 +5 页, clamp 到 606 页上限)
        p0 = 2 + (int(start) or 0) * 5
        pages = [1, p0, p0 + 1, p0 + 2, p0 + 3, p0 + 4]
        pages = [p for p in pages if p <= 606]
    per = min(max(limit, 12), 30)  # 实测 itemsPerPage 上限 30(40 直接 422)
    out = []
    seen = set()
    cap = max(limit, len(pages) * per)
    for pn in pages:
        if len(out) >= cap:
            break
        if aggnet._CRAWL_STOP.is_set():
            break  # 用户停止: 页间即时退出(API 0.4s/页, 8 页窗口曾整段跑完)
        try:
            r = aggnet.woc_api(
                base,
                "/api/video/getVideoList",
                {"typeid": 4, "page": pn, "itemsPerPage": per, "sort": "time"},
            )
        except Exception:
            # 【P2-1】失败即止(2026-08-24, 同 mogu 分支): 网络异常继续翻后续页
            # 会让调用方按窗口推进游标越过本失败页(永久丢失); break 后本页号 =
            # 下轮起始页原位重试
            break
        d = r.get("data")
        vids = d.get("videos") if isinstance(d, dict) else (d or [])
        if not vids:
            break  # 越过目录尾部(实测 606 页后为空), 停止浪费请求
        for v in vids:
            vid = v.get("id")
            t = (v.get("name") or "").strip()
            if not vid or vid in seen or len(t) < 4:
                continue
            seen.add(vid)
            ttags = [
                x.get("tagname")
                for x in (v.get("tags") or [])
                if x and x.get("tagname")
            ]
            tags = "卧槽色" + (("," + ",".join(ttags[:3])) if ttags else "")
            it = {
                "title": t[:80],
                "views": 0,
                "duration": v.get("duration") or "",
                "cover": v.get("bpic") or "",
                "page_url": base + "/video/" + str(vid),
                "tags": tags,
                "extra_tags": tags,
                "section": sec_by_type.get(v.get("typeid")) or sec_name,
                "type": "video",
            }
            it["site"] = "wocaose"
            it["cover"] = _clean_cover(it.get("cover") or "")
            out.append(it)
            if len(out) >= cap:
                break
    # 专题(精品专题 = 合集, 2026-08-14 用户: 必须归入合集栏目):
    # 每轮拉取窗口内专题的全部视频, 以 album 条目入库(非深爬 6 个/轮, 深爬 30 个/轮)
    try:
        tps = _woc_fetch_topics(base, limit, deep=deep, start=start)
        if tps:
            seen2 = set(x["page_url"] for x in out)
            for tp in tps:
                if tp["page_url"] not in seen2:
                    seen2.add(tp["page_url"])
                    out.append(tp)
    except Exception:
        pass
    return out


def _crawl_wocaose_loop(stop_after_empty=3, max_pages=0, limit=30):
    """卧槽色持续爬: 页码轮换(getVideoList page 参数), 服务端忽略 typeid(12 分区同列表)。
    每轮 5 个新页(2026-08-15 提速, 原 3 页); 全库 606 页 ≈ 101 轮爬完自动停。
    页码游标存 kv(crawlc_wocaose_0) — 与 fetch_list/_deep_fetch_site 统一同键
    (原 crawlc_wocaose_p 独立键互不相通), 重启续爬。"""
    import time as _t
    import aggnet
    import aggstore

    # 注: crawlc_wocaose_0 游标键被持续爬(+1/轮, start=批起始页)/fetch_list/
    # deep(start=8 页窗口号×8) 多入口共用且单位不同(已知现状, 不做键位重构)
    step = _cursor_next(
        "wocaose", 0, 0
    )  # 游标语义: 页码窗口游标(crawlc_wocaose_0, 基线 0)
    if step > 120:  # 旧 3 页/轮时代残留游标(曾到 200+): 归一化, 防 605+ 空页请求
        step = 0
    empty_streak = 0
    while not aggnet._CRAWL_STOP.is_set():
        aggnet._prog2(cur_section="免费试看", cur_page=step + 1, round=1)
        items = _wocaose_fetch_list(limit, deep=False, start=step)
        n = 0
        if items:
            try:
                n = aggstore.upsert_videos(items)
            except Exception:
                n = 0
            aggnet._prog2(fetched=len(items), added=n, scanned=1)
        # 【2026-08-23 修复】空轮判定改看 upsert 新增数(同 jvlook):
        # 有内容但 0 新增(整批已入库旧内容)也累计, 防同批内容反复抓不自停
        empty_streak = 0 if n > 0 else empty_streak + 1
        if empty_streak >= stop_after_empty:
            aggnet._prog2(hint="卧槽色连续 %d 轮无新增, 本轮暂停" % stop_after_empty)
            break
        if not items:
            _t.sleep(2)
        step += 1
        _cursor_commit("wocaose", 0, step)  # kv 持久化: 重启后续爬
        # 【2026-08-24】边界对齐(入口归一为 >120): step=120 是最后一个有效窗口
        # (p0=2+120*5=602 -> 页 602-606 恰为池底), 必须在本会话内跑完;
        # 旧 break >=120 使末窗只能靠下轮"kv=120 未触发归一"多撑一轮,
        # 且停止文案"全库已爬完"时其实还差末一批
        if step > 120:
            aggnet._prog2(hint="卧槽色全库已爬完, 自动停止")
            break
        if max_pages and step > max_pages:
            break
    aggnet._prog2(
        running=False,
        hint="已停止" if aggnet._CRAWL_STOP.is_set() else "完成",
    )


_C.SITES["wocaose"] = {
    "name": "卧槽色",
    "pages": [],
    "parse": parse_wocaose_list,
    "play": play_wocaose,
    # 【2026-08-23 尾车道】剖析实锤: 全加密 API 串行 + 冷库专题解析(47.7s/轮)
    # 使其独占 refresh_all 87% 墙钟(61s/70s) — 标记后主轮不再等它,
    # 转入后台 daemon 继续爬(数据照常入库, 新一轮启动自动中止旧尾车道)
    "bg_lane": True,
}
