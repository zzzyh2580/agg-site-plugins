# -*- coding: utf-8 -*-
# M2 拆分: 站 [91quanji] 专属代码。由 tools 生成; conf 于文件底部注册进 _common.SITES。

from . import _common as _C

import re
import time
import aggnet
from urllib.parse import urljoin
from bs4 import BeautifulSoup

from ._common import (
    SITES,
    _clean_cover,
    _full,
)

# ---------------- 91quanji(XOR-128) ----------------
# 2026-08-15 深度优化实测(走 NanoVPN):
#   ①列表: 首页聚合 48 条(无游标, 最新链 1 页封顶属源站设计), tag.jsp 12 条/页
#     游标链(&p={hash} 相对链接, chevron 正则匹配 OK, 实测 500+ 页池);
#   ②封面: pics.mugua01.cfd 必须带 Referer=91quanji.com(无 Referer 403,
#     aggnet._IMG_REFERERS 已映射, 实测带 REF 200 + JPEG 魔数 ffd8ffe0);
#   ③播放: 详情页 eval(I("...")) XOR 混淆 → url: '...' m3u8 直链;
#     **m3u8 带 v=<时间戳>-<sig> 短签名(实测 2 分钟龄 200)** — 已入 aggnet
#     短签名单 TTL 300s + _sig_check 增加 v= 形态解析(缓存命中超龄自动重解析)。
# 注意: str.translate 的 dict 键必须是整数码点(用 chr 键会全部忽略, 曾导致
# 解密失效回归 — 2026-08-15 实测修正)。
_QJ_XOR_TBL = {c: chr(c ^ 128) for c in range(0x10000)}
def _qj_xor(s):
    """91quanji XOR-128 解密(字符级, 与站方 JS charCodeAt^128 一致, 生产实测可播)。
    2026-08-14 血泪: 曾改字节级优先 — 对字符级混淆数据, ASCII 字符 XOR 后
    是 0x80-0xFF 单字节, 非合法 UTF-8 被 decode 全丢, URL 提取全废(回归);
    字节级仅在站方按 UTF-8 字节流混淆时才成立(与页面形态不符) → 回退字符级。
    多字节字符(中文/代理对)字符级 XOR 仍可逆且不抛异常(纯码点运算)。
    2026-08-15: 生成器逐字符改查表 translate(0x10000 全码点表一次构建) —
    949 字符混淆串耗时从 ~0.2ms 降到 ~0.02ms(详情页解析热路径)。"""
    try:
        return s.translate(_QJ_XOR_TBL)
    except Exception:
        try:
            return "".join(chr(128 ^ ord(c)) for c in s)
        except Exception:
            return s
_QJ_BASE = "https://91quanji.com"
_QJ_BASE_CACHE = {"ts": 0.0, "val": ""}
def _qj_base():
    """91quanji 基址: kv `qj_base` 覆盖 > 默认(仿 jksole _jks_base 模式,
    2026-08-23 新增 — 域名漂移时 call("kv_set",["qj_base",url]) 免重编译换域)。"""
    now = time.time()
    c = _QJ_BASE_CACHE
    if (
        c["val"] and now - c["ts"] < 300
    ):  # 【P3-2】5min memo(原 24h 使 kv 换域最长一天不生效)
        return c["val"]
    b = _QJ_BASE
    try:
        import aggstore

        v = (aggstore.get_kv("qj_base", "") or "").strip()
        if v.startswith("http"):
            b = v.rstrip("/")
    except Exception:
        pass
    c["val"] = b
    c["ts"] = now
    return b
def parse_91quanji_list(html):
    soup = BeautifulSoup(html, "html.parser")
    items = []
    seen = set()
    for a in soup.find_all("a", href=True):
        href = a["href"]
        m = re.search(r"watch\.jsp\?v=([\w]+)", href)
        if not m or m.group(1) in seen:
            continue
        seen.add(m.group(1))
        href = _full(href, _qj_base())
        title = a.get("title") or ""
        img = a.find("img")
        cover = (img.get("data-src") or img.get("src") or "") if img else ""
        if not title:
            t = a.find("h5") or a.find("span")
            title = t.get_text(strip=True) if t else "91quanji #" + m.group(1)
        items.append(
            {
                "title": title,
                "views": 0,
                "duration": "",
                "cover": cover,
                "page_url": href,
                "tags": "",
                "type": "video",
            }
        )
    return items
def _qj_next_cursor(html, base_url):
    """91quanji 游标分页: 下一页 = <a href="..."><i class="icon-chevron-right"></i></a>
    (实测 ?page=N 无效, 游标链 &p={hash} 500+ 页 6000 条池; 无 next 箭头返回 None=末页)"""
    m = re.search(
        r'<a href="([^"]*)"[^>]*>\s*<i class="icon-chevron-right"></i>', html or ""
    )
    if not m:
        return None
    href = m.group(1)
    if href.startswith("http"):
        return href
    # 【2026-08-23】kv 换域跟随: 老域游标页的相对链接按当前配置域解析
    base_url = _qj_base() if not (base_url or "").startswith(_qj_base()) else base_url
    return urljoin(base_url, href)
_QJ_CURSORS = {}  # 91quanji 持续爬: 分区 URL -> 当前游标(断点续爬, 不重扫头部)
def _qj_crawl(pg, limit, max_pages=8, persist_cursor=False, kv_key=""):
    """91quanji 游标分页链式抓取: 从 pg["url"](或游标)开始, 每页解析列表 +
    提取 next 游标跳转, 抓满 max_pages 页或末页(None)停止。
    persist_cursor: 持续爬用, 本段末游标存 kv(kv_key, 重启续爬) + 内存 _QJ_CURSORS。
    内容回填(cover 清洗/section/extra_tags/site)与 _fetch_page 尾部一致。
    (2026-08-14: 删 conf 死参 — 函数体从未使用, 仅 pg/limit 等生效;
     【P3-2】删 offset 死参及其跳页循环 — 三个调用点均从未传入)"""
    import aggstore as _as

    out = []
    seen = set()
    cur = pg["url"]
    # 游标语义: URL 链式游标(非页码) — 值为下一页完整 URL(&p={hash} 链),
    # 空串 = 到末页回绕; 与 _cursor_* 页码族语义不同, 保留裸 kv 读写
    if persist_cursor:
        cur = (
            _as.get_kv(kv_key or "crawlc_91quanji", "")
            or _QJ_CURSORS.get(pg["url"], "")
            or pg["url"]
        )
    for _ in range(max(1, int(max_pages))):
        if aggnet._CRAWL_STOP.is_set():
            break  # 用户停止: 链式页间即时退出
        data, code, _ = aggnet.http_get(cur)
        if code != 200 or not data:
            break
        txt = data.decode("utf-8", "ignore")
        items = []
        try:
            items = parse_91quanji_list(txt)
        except Exception:
            items = []
        for it in items:
            if it.get("page_url") in seen:
                continue
            seen.add(it.get("page_url"))
            it["site"] = "91quanji"
            cov = it.get("cover") or ""
            if cov.startswith("//"):
                cov = (
                    "https:" + cov
                )  # 协议相对补全(同 91porny 教训, 源站图床常省略 scheme)
            it["cover"] = _clean_cover(cov)
            if pg.get("tag"):
                if it.get("section"):
                    it["section"] += "," + pg["tag"]
                else:
                    it["section"] = pg["tag"]
            it["extra_tags"] = it.get("tags") or ""
            out.append(it)
        if len(out) >= max(1, limit):
            # 【C2 2026-08-23】limit 达成先持久化"下一页"游标再退出 —
            # 旧版直接 break 跳过下方 set_kv, 本页已入库但 kv 停在上页,
            # 下轮重抓当前页一次
            nxt2 = _qj_next_cursor(txt, cur)
            if persist_cursor and nxt2 and nxt2 != cur:
                _QJ_CURSORS[pg["url"]] = nxt2
                _as.set_kv(kv_key or "crawlc_91quanji", nxt2)
            break
        nxt = _qj_next_cursor(txt, cur)
        if not nxt or nxt == cur:
            if persist_cursor:
                _QJ_CURSORS.pop(pg["url"], None)  # 已到末页: 清除游标, 下轮从头
                _as.set_kv(kv_key or "crawlc_91quanji", "")
            break
        cur = nxt
        if persist_cursor:
            # 持久化"下一页"(曾持久化已抓页 cur -> 下轮重复抓同页, 游标永不前进,
            # 实测 91quanji 三连轮 0 新增)
            _QJ_CURSORS[pg["url"]] = cur
            _as.set_kv(kv_key or "crawlc_91quanji", cur)
    return out
def _qj_m3u8_from_html(txt):
    """91quanji 详情页 HTML -> m3u8 直链(play_91quanji 与 enrich_detail 共享 —
    打开详情时 enrich 已抓同一详情页, 顺带 XOR 解码写 play_cache, 点播放 0 请求秒开,
    不再重复抓同一详情页)。"""
    if not txt:
        return ""
    # XOR-128 混淆串必须 UTF-8 解码(实测: latin-1 会拆错多字节字符导致解密错乱)
    # (2026-08-15) 双引号/单引号变体都支持(防站方改版只换引号);
    # 2026-08-14 实测站方现用 eval(I("...")) 双引号形态
    m = None
    for pat in (r'eval\(I\("([^"]+)"\)\)', r"eval\(I\('([^']+)'\)\)"):
        m = re.search(pat, txt)
        if m:
            break
    if m:
        dec = _qj_xor(m.group(1))
        # url:/src: 双形态(实测 url: '...', src: 变体防改版);
        # \\/ 转义清理(JS 字符串内反斜杠斜杠, 91porn 同款教训)
        m2 = re.search(r"(?:url|src):\s*'([^']+)'", dec)
        if not m2:
            m2 = re.search(r'(?:url|src):\s*"([^"]+)"', dec)
        if m2:
            u = m2.group(1).replace("\\/", "/").replace("&amp;", "&")
            if u.startswith("http"):
                return u
    m = re.search(r'https?://[^"\'<>\s]+\.m3u8[^"\'<>\s]*', txt, re.I)
    if m:
        return m.group(0)
    return ""
def play_91quanji(page_url):
    # 非法详情 URL 快速失败(历史垃圾行 https://91quanji/<时间戳> 等,
    # 不浪费网络请求; 曾每个垃圾行白抓一次 DNS 失败)
    if not re.search(r"watch\.jsp\?v=[\w]+", page_url or ""):
        return {"direct_url": "", "play_type": "", "error": "无效播放页地址"}
    # 【2026-08-22 用户: 解析慢】retries 1→0(默认 8s×2=16s 最坏) — 详情页单请求
    # 失败快速报错交 selfHeal; 打开详情时 enrich 已写 play_cache(点播秒开),
    # 冷路径的二次重试只是把失败感知拖慢一倍
    data, code, _ = aggnet.http_get(page_url, retries=0)
    if code != 200 or not data:
        return {"direct_url": "", "play_type": "", "error": "详情页临时限流(code=403), 请等几秒后重试; 多次失败请换 VPN 节点"}
    txt = data.decode("utf-8", "ignore")
    u = _qj_m3u8_from_html(txt)
    if u:
        return {
            "direct_url": u,
            "play_type": "m3u8",
            "error": "",
        }
    return {"direct_url": "", "play_type": "", "error": "未找到播放源"}
def _crawl_91quanji_loop(stop_after_empty=3, max_pages=0, limit=20):
    """91quanji 持续爬: 游标链续爬(每分区游标字典存当前 URL, 断点续爬不重扫;
    游标到末页(无 next 箭头)自动清除, 下轮从头重扫 — 源站首页新帖会推进游标链)。
    (2026-08-14 P2c 提速) 分区链并行(4 路) + 每分区 5 跳/轮(原 2 跳串行 —
    6000 条池 500 跳/分区, 2 跳/轮需 250 轮才到池尾; 5 跳并行 4 分区 ≈ 55 请求
    约 20s/轮, 覆盖 660 条)。"""
    import time as _t
    import aggnet
    import aggstore
    from concurrent.futures import ThreadPoolExecutor

    conf = SITES.get("91quanji")
    ps = conf["pages"] if conf else []
    if not ps:
        aggnet._prog2(running=False, hint="站点无分区配置")
        return
    round_no = 1
    idle_rounds = 0  # 【2026-08-23 补】连续 3 轮 0 新增自停(原唯一无自动停的特例循环)
    while not aggnet._CRAWL_STOP.is_set():
        round_added = 0

        def _qj_one(pg, i):
            try:
                aggnet._set_deadline_ts(
                    aggnet._dl_ts()
                )  # A4: 继承父线程预算(通常无, no-op)
                return _qj_crawl(
                    pg,
                    max(limit, 10),
                    max_pages=5,
                    persist_cursor=True,
                    kv_key="crawlc_91quanji_%d" % i,
                )
            except Exception:
                return []

        with ThreadPoolExecutor(max_workers=4) as ex:
            futs = [(i, pg, ex.submit(_qj_one, pg, i)) for i, pg in enumerate(ps)]
            for i, pg, f in futs:
                if aggnet._CRAWL_STOP.is_set():
                    break
                tag = pg.get("tag") or pg["url"]
                aggnet._prog2(cur_section=tag, cur_page=0, round=round_no)
                try:
                    page_items = f.result()
                except Exception:
                    page_items = []
                if page_items:
                    try:
                        n = aggstore.upsert_videos(page_items)
                    except Exception:
                        n = 0
                    round_added += n
                    aggnet._prog2(fetched=len(page_items), added=n, scanned=1)
                else:
                    aggnet._prog2(hint="分区「%s」暂无内容, 已到末页" % tag)
                _t.sleep(0.5)
        if round_added == 0:
            idle_rounds += 1
            if idle_rounds >= 3:
                aggnet._prog2(
                    running=False,
                    hint="连续 %d 轮无新增, 已自动停止(可重新点持续爬取)" % idle_rounds,
                )
                break
        else:
            idle_rounds = 0
        round_no += 1
        aggnet._prog2(round=round_no, hint="第 %d 轮完成 → 继续" % (round_no - 1))
        if max_pages and round_no > max_pages:
            break
    aggnet._prog2(
        running=False,
        hint="已停止" if aggnet._CRAWL_STOP.is_set() else "完成",
    )

_C.SITES['91quanji'] = (
{
        "name": "91全集",
        "pages": [
            {"url": "https://91quanji.com/", "tag": "最新"},
            {"url": "https://91quanji.com/tag.jsp?t=5y9kg97rdzxe", "tag": "国产精品"},
            {"url": "https://91quanji.com/tag.jsp?t=649e2zxgw10p", "tag": "国产自拍"},
            {"url": "https://91quanji.com/tag.jsp?t=z8y32yqgdemj", "tag": "天美"},
            {"url": "https://91quanji.com/tag.jsp?t=7wxkgwqgm60p", "tag": "蜜桃"},
            {"url": "https://91quanji.com/tag.jsp?t=onmvrndgxzw3", "tag": "精东"},
            {"url": "https://91quanji.com/tag.jsp?t=e1mqglprj3v8", "tag": "麻豆"},
            {"url": "https://91quanji.com/tag.jsp?t=poy4gx4rqwxv", "tag": "91制片厂"},
            {"url": "https://91quanji.com/tag.jsp?t=k1o721d2zp8l", "tag": "台湾swag"},
            {
                "url": "https://91quanji.com/tag.jsp?t=qyl9gmx236dp",
                "tag": "星空无限传媒",
            },
            {"url": "https://91quanji.com/tag.jsp?t=0598gp923vod", "tag": "其他传媒"},
        ],
        "parse": parse_91quanji_list,
        "play": play_91quanji,
    }
)

