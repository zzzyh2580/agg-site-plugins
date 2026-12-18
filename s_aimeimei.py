# -*- coding: utf-8 -*-
# M2 拆分: 站 [aimeimei] 专属代码。由 tools 生成; conf 于文件底部注册进 _common.SITES。

from . import _common as _C

import re
import threading
import time
import aggnet
from bs4 import BeautifulSoup

from ._common import (
    _cover_scheme_fix,
    _full,
)

# ---------------- 91porny ----------------
# ---------------- aimeimei(爱妹妹, WordPress 图文/视频站) ----------------
# 列表: 首页/分类页 div.post.grid(懒加载 data-src 封面); 内容页 JSON-LD contentUrl 泄露 mp4 直链
# (cdn.yamishe.org 防盗链: 必须带 Referer, 支持 Range 206 -> ExoPlayer 可流式播放)
# 2026-08-15 A3 可维护性: 域名集中到 _AIMEI_HOST/_AIMEI_BASE — 换域只改这一处
# (列表选择器/详情 Referer/直链校验/SITES pages 全部自动跟随)。
# 【2026-08-25 KV 化】域名漂移时 call("kv_set",["aimeimei_base","https://新域"])
# 免重编译换域(仿 _qj_base 模式); host/base/referer/直链正则全部派生自
# _aimei_conf()(5min memo)。SITES 注册的 pages/headers 在模块导入时物化,
# kv 换域后重启进程全量生效。
_AIMEI_HOST = "aimeimei520.com"
_AIMEI_BASE = "https://" + _AIMEI_HOST
_AIMEI_CACHE = {"ts": 0.0}


def _aimei_conf():
    """返回 dict(host/base/ref/re): aimeimei 当前生效域配置(kv 覆盖 > 默认)。
    re = 内容页 URL 直链校验正则(随 host 动态编译, 曾是模块级静态编译 —
    kv 换域后校验仍按旧域拒绝新直链的隐患, 现随 memo 一致刷新)。"""
    now = time.time()
    c = _AIMEI_CACHE
    if c.get("host") and now - c["ts"] < 300:
        return c
    host, base = _AIMEI_HOST, _AIMEI_BASE
    try:
        import aggstore

        v = (aggstore.get_kv("aimeimei_base", "") or "").strip()
        if v.startswith("http"):
            base = v.rstrip("/")
            host = re.sub(r"^https?://([^/:]+).*", r"\1", base) or host
    except Exception:
        pass
    c["host"] = host
    c["base"] = base
    c["ref"] = base + "/"
    c["re"] = re.compile(r"^https?://(?:www\.)?" + re.escape(host) + r"/\d+[^\"'\s]*$")
    c["ts"] = now
    return c


# aimeimei 秒级预览片段文件名(_00h00mXXs = 5-8 秒; 完整正片为分钟级, 域名/尺寸可变)。
# 2026-08-15 A2: 文件名前缀两种形态 — `vid0067_...`(v+id)与 `v003_...`(v+纯数字),
# 旧正则 `v\d+_` 只匹配后者, vid 前缀的 37s 预览漏网混入 videos(点开是 5-8 秒片段)。
_AIMEI_PREVIEW_RE = re.compile(r"/v(?:id)?\d+_[^/\s]*_00h00m\d+s\.mp4", re.I)
# 正片最小字节(2026-08-15 A3 实测: 预览 5-8 秒 1-10MB, 完整正片 52MB-3GB,
# 最接近的实测正片 51949409B — 10MB 阈值安全; 文件名过滤之外的命名变体兜底)。
_AIMEI_MIN_FULL = 10 * 1024 * 1024
# 直链可用性进程内缓存(2026-08-15 A3): 播放校验/缓存命中校验/预热/自愈共用 —
# 同 URL 首次 Range 探测后 1h 内免网络(死链负缓存 3min 可复活)。
# 实测每探测一次 = 一次完整 RTT(模拟器代理 2-3.2s), 缓存后命中路径零网络。
_AIMEI_OK_CACHE = {}  # url -> (ok, size, ts)
_AIMEI_OK_TTL = 3600
_AIMEI_BAD_TTL = 180
_AIMEI_CACHE_LOCK = threading.Lock()


def parse_aimeimei_list(html):
    soup = BeautifulSoup(html, "html.parser")
    items = []
    for card in soup.select("div.post.grid, div.grid-item, article"):
        a = card.select_one('a[href*="%s/"], a[rel="bookmark"]' % _aimei_conf()["host"])
        if not a or not a.get("href"):
            continue
        href = _full(a["href"], _aimei_conf()["base"])  # 相对路径(如 /123.html)补全
        if not _aimei_conf()["re"].match(href):
            continue
        title = a.get("title") or a.get_text(strip=True) or ""
        if not title or len(title) < 4:
            continue
        img = card.select_one("img.thumb, img")
        cover = ""
        if img:
            cover = (
                img.get("data-src") or img.get("data-original") or img.get("src") or ""
            )
            # 【P2-C】协议相对 // 补全(否则被 _clean_cover 静默清空)
            cover = _cover_scheme_fix(cover)
            if cover.startswith("data:"):
                cover = ""
        tags = []
        for tm in card.select("a[href*='/cat-'], .cat a, a[href*='category']"):
            t = tm.get_text(strip=True)
            if t and len(t) < 10:
                tags.append(t)
        vtype = "video"
        # 合集判定(2026-08-15 A2 修复): 标题 [NVMP] 形态多样 —
        # [2V7P] 常规 / [10V0P] 纯视频合集(无图片) / [23V+735P] 带 '+' 分隔 /
        # [1V26P] 图文混合。旧正则 `\[(\d+)V(\d+)P` 匹配不到 [10V0P](np=0 落入
        # video)与 [23V+735P]('+' 无法匹配) — 多视频合集被误归视频区的根因。
        m = re.search(r"\[(\d+)\s*V(?:\+?\s*(\d+))?\s*P", title)
        if m:
            nv, np_ = int(m.group(1)), int(m.group(2) or 0)
            if nv == 0 and np_ > 0:
                vtype = "image"
            elif nv >= 2 or (nv == 1 and np_ > 0):
                vtype = "album"
        items.append(
            {
                "title": title,
                "views": 0,
                "duration": "",
                "cover": cover,
                "page_url": href,
                "tags": ",".join(tags[:6]),
                "type": vtype,
            }
        )
    seen, out = set(), []
    for it in items:
        if it["page_url"] not in seen:
            seen.add(it["page_url"])
            out.append(it)
    return out


def _ami_urls_from_html(t):
    """提取 aimeimei 详情页全部 mp4 直链。2026-08-14 P4b 实锤改版:
    页面已无 JSON-LD contentUrl, 改内嵌 JS `var urls = 'u1,u2,...'.split(',')`
    逗号拼接串 — 旧正则把整串匹配成单个 URL(直接_url 含逗号必播失败 ->
    selfHeal 重解析拿同串 -> 误报"播放源未变化")。
    现按逗号拆分, 兼容 contentUrl JSON 数组/逗号串两种形态。返回去重 URL 列表。"""
    urls = []
    pats = (
        r'contentUrl["\']?\s*:\s*["\'](https?://[^"\']+[.]mp4[^"\']*)',
        r"https?://cdn[.]yamishe[.]org/f/[^\"'<> ,]+[.]mp4[^\"'<> ,]*",
    )
    for pat in pats:
        for m in re.finditer(pat, t):
            seg = m.group(1) if m.groups() else m.group(0)
            for u in seg.replace("\\/", "/").split(","):
                u = u.strip()
                if u.startswith("http") and u not in urls:
                    urls.append(u)
    return urls


def _ami_probe(u):
    """aimeimei 直链探测(Range 0-0 + Referer, cdn.yamishe.org 防盗链必须带
    Referer 才 206 — 与 PlayerActivity ExoPlayer 行为一致)。
    返回 (ok, size): size = Content-Range 总字节数(无该头为 -1)。
    进程内缓存: 正缓存 1h(播放/缓存校验/预热/自愈共用, 重复探测零网络),
    负缓存 3min(死链可能复活)。"""
    if not u or not u.startswith("http"):
        return False, -1
    now = time.time()
    with _AIMEI_CACHE_LOCK:
        hit = _AIMEI_OK_CACHE.get(u)
        if hit:
            ok, size, ts = hit
            ttl = _AIMEI_OK_TTL if ok else _AIMEI_BAD_TTL
            if now - ts < ttl:
                return ok, size
    ok, size = False, -1
    try:
        data, code, hdrs = aggnet.http_get(
            u,
            headers={"Range": "bytes=0-0", "Referer": _aimei_conf()["ref"]},
            timeout=4,
            retries=0,
            throttle=False,
            max_bytes=2048,
            want_headers=True,
        )
        if code in (200, 206):
            ok = True
            cr = (hdrs or {}).get("Content-Range") or ""
            if "/" in cr:
                try:
                    size = int(cr.split("/")[-1])
                except Exception:
                    size = -1
    except Exception:
        ok = False
    with _AIMEI_CACHE_LOCK:
        _AIMEI_OK_CACHE[u] = (ok, size, time.time())
        if len(_AIMEI_OK_CACHE) > 150:  # 懒淘汰: 只清 2h 前的旧条目
            stale = [k for k, v in _AIMEI_OK_CACHE.items() if time.time() - v[2] > 7200]
            for k in stale:
                _AIMEI_OK_CACHE.pop(k, None)
    return ok, size


def _ami_url_ok(u):
    """兼容旧签名: 直链可用性校验(带缓存)。"""
    return _ami_probe(u)[0]


def _ami_url_ok_cached(u):
    """仅进程内缓存判定(零网络): True=已探过且可用, False=已探过且死链,
    None=未探测过(调用方信任直链, 死链由 selfHeal 重解析兜底)。
    S7b: parse_play 缓存命中路径用(原 _ami_url_ok 命中必网络 Range 0-0,
    慢网 2-3s — "打开详情->点播" 被探测拖慢; 直链由 enrich/play 刚写入
    (mp4 无签名, 12h 内死链概率低), 未探测的放行安全)。"""
    if not u:
        return False
    now = time.time()
    with _AIMEI_CACHE_LOCK:
        hit = _AIMEI_OK_CACHE.get(u)
        if hit:
            ok, _size, ts = hit
            if now - ts < (_AIMEI_OK_TTL if ok else _AIMEI_BAD_TTL):
                return ok
    return None


def _ami_pick(urls, limit, workers=8, min_size=_AIMEI_MIN_FULL):
    """候选直链分批并行校验(2026-08-15 A3 提速核心 + G5 再提速):
    旧逻辑逐个串行 Range 探测 — 前几个候选死链时 N×2-3s 串行排队(大合集
    候选几十个最坏 8×4s=32s); 现按 workers 一批并发, 批内取原顺序第一个可用,
    全死继续下一批 — 最坏降到 ceil(N/workers) 批 × 单批延迟。
    G5(2026-08-15): workers 4→8 — aimeimei 大合集(17 段)候选 limit=8
    时 2 批串行变 1 批(每批延迟 = 最慢探测 2-4s), 点播提速 1-4s。
    预查缓存: 已探测过的候选零网络直接命中(播放/预热/自愈重复路径秒返),
    常见场景(首候选已缓存 OK)不白等整批探测。
    min_size: 优先取大于该字节数的候选(预览小文件跳过, 文件名过滤的
    命名变体兜底); 全部候选均小于 min_size 或均死返回 (None, -1)。
    返回 (url, size)。"""
    cands = urls[:limit]
    if not cands:
        return None, -1
    import concurrent.futures as _cf

    best_unknown = (None, -1)  # 第一个可用但服务器未给大小的(无法判断, 兜底接受)
    now = time.time()
    uncached = []
    with _AIMEI_CACHE_LOCK:
        for u in cands:
            hit = _AIMEI_OK_CACHE.get(u)
            if hit:
                ok, size, ts = hit
                if now - ts < (_AIMEI_OK_TTL if ok else _AIMEI_BAD_TTL):
                    if not ok:
                        continue  # 负缓存(死链): 跳过免网络
                    if size > 0 and min_size > 0 and size < min_size:
                        continue  # 缓存小文件(预览特征): 跳过
                    return u, size
            uncached.append(u)
    for i in range(0, len(uncached), workers):
        batch = uncached[i : i + workers]
        with _cf.ThreadPoolExecutor(max_workers=min(workers, len(batch))) as ex:
            fs = [ex.submit(_ami_probe, u) for u in batch]
            res = {}
            for f, u in zip(fs, batch):
                try:
                    res[u] = f.result()
                except Exception:
                    res[u] = (False, -1)
        for u in batch:
            ok, size = res[u]
            if not ok:
                continue
            if size > 0:
                if min_size <= 0 or size >= min_size:
                    return u, size
                continue  # 小文件: 预览特征, 跳过换下一个候选
            if best_unknown[0] is None:
                best_unknown = (u, size)
    return best_unknown


def play_aimeimei(page_url):
    """详情页提取 mp4 直链(防盗链需 Referer, ExoPlayer 经 okhttp 自动带)。
    URL 必须编码(文件名常含空格/括号, 未编码会 ERR 4)。
    注意: 页面同时给出 完整正片(几百 MB) 与 预览片段(5-8 秒小文件,
    文件名带 00h00mXXs 秒级时长) — 预览必须过滤, 否则正片失败自动切到预览。
    2026-08-14 P4b: ①页面改版 contentUrl -> var urls 逗号串(见 _ami_urls_from_html);
    ②本地库分支候选逐个校验(带 Referer), 死链跳过换下一个, 全死走详情页重抓;
    ③提取结果同样校验, 无可用直链返回明确错误(不再返回坏地址
    -> selfHeal 不再误报"播放源未变化")。
    2026-08-15 A3: 候选校验改 _ami_pick 分批并行 + 进程内可用性缓存(死链快失败,
    重复播放/缓存命中校验零网络); 新增尺寸过滤(Content-Range 总字节 < 10MB
    视为命名变体预览跳过 — 文件名过滤的兜底, 实测正片最小 52MB)。"""
    try:
        import aggstore

        vid = aggstore.find_by_url("aimeimei", page_url or "")
        if vid:
            v = aggstore.get_video(vid) or {}
            vs = []
            for u in v.get("videos") or []:
                for piece in str(u).split(","):
                    piece = piece.strip()
                    if (
                        piece.startswith("http")
                        and not _AIMEI_PREVIEW_RE.search(piece)
                        and piece not in vs
                    ):
                        vs.append(piece)
            if vs:
                u, _size = _ami_pick(vs, limit=8)
                if u:
                    return {
                        "direct_url": u,
                        "play_type": "mp4",
                        "play_urls": vs,
                        "videos": vs,
                        "cover": v.get("cover") or "",
                        "error": "",
                    }
    except Exception:
        pass
    data, code, _ = aggnet.http_get(
        page_url, headers={"Referer": _aimei_conf()["ref"]}, timeout=8, retries=0
    )
    if code != 200 or not data:
        return {"direct_url": "", "play_type": "", "error": "详情页临时限流(code=403), 请等几秒后重试; 多次失败请换 VPN 节点"}
    t = data.decode("utf-8", "ignore")
    urls = _ami_urls_from_html(t)
    if not urls:
        return {"direct_url": "", "play_type": "", "error": "未找到播放源(可能需登录)"}
    # 过滤秒级预览片段(文件名 00h00mXXs = 5-8 秒预览, 完整正片为 分钟级;
    # 2026-08-14 加强: 域名/尺寸可变, 不再写死 amm33.xyz)
    # 【2026-11-26 修复】全短片段 = 源站本身就是多段短视频合集(实测 /60009
    # 共 21 段 6-55s, CDN 200 可拉), 不是"正片缺失"; 仅候选 <3 条才判仅预览。
    _all_urls = list(urls)
    _album_short = False
    urls = [u for u in urls if not _AIMEI_PREVIEW_RE.search(u)]
    if not urls:
        if len(_all_urls) >= 3:
            urls = _all_urls
            _album_short = True
        else:
            return {"direct_url": "", "play_type": "", "error": "未找到完整视频(仅预览)"}
    # URL 编码(保留 URL 结构字符): 文件名空格/括号等必须编码, 否则播放 ERR 4
    import urllib.parse as _up

    def _enc(u2):
        try:
            # 移除 '+' from safe: 强制空格编码为 %20, 防止某些 CDN 拒绝 + 编码
            return _up.quote(u2, safe="/:?&=%,-._~'")
        except Exception:
            return u2

    enc = [_enc(u) for u in urls]
    # 分批并行校验(带 Referer Range 0-0), 取第一个可拉的; 全死返回明确错误
    # (2026-08-14 P4b: 大合集候选几十个, 逐个 4s 超时太慢 — 校验前 8 个即可;
    # 2026-08-15 A3: 8 个候选 4 路并行, 死链快失败, 最坏 2 批而非 8 次串行)
    u, _size = _ami_pick(
        enc, limit=8, min_size=0 if _album_short else _AIMEI_MIN_FULL
    )
    if u:
        return {
            "direct_url": u,
            "play_type": "mp4",
            "play_urls": enc,
            "videos": enc,
            "error": "",
        }
    return {
        "direct_url": "",
        "play_type": "",
        "error": "视频文件源站已删除或不可达(防盗链/区域变化): 可尝试在源站打开",
    }


_C.SITES["aimeimei"] = {
    "name": "爱妹妹",
    "pages": [
        {"url": _aimei_conf()["base"] +  "/", "tag": "最新"},
        {"url": _aimei_conf()["base"] +  "/all/?o=view", "tag": "最热浏览"},
        {"url": _aimei_conf()["base"] +  "/all/?o=recommend", "tag": "站长推荐"},
        {
            "url": _aimei_conf()["base"] +  "/gedaremenbozhu/fulijixiezhen/",
            "tag": "福利姬写真",
        },
        {
            "url": _aimei_conf()["base"] +  "/gedaremenbozhu/wangluo/",
            "tag": "网络热门",
        },
        {"url": _aimei_conf()["base"] +  "/erciyuan/", "tag": "动漫动画"},
        {
            "url": _aimei_conf()["base"] +  "/gedaremenbozhu/chuanmei/",
            "tag": "传媒系列",
        },
        {
            "url": _aimei_conf()["base"] +  "/gedaremenbozhu/waiweinv/",
            "tag": "外围女",
        },
        {"url": _aimei_conf()["base"] +  "/gedaremenbozhu/qita/", "tag": "博主私拍"},
    ],
    "parse": parse_aimeimei_list,
    "play": play_aimeimei,
    "headers": {"Referer": _aimei_conf()["ref"]},
}
