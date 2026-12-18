# -*- coding: utf-8 -*-
# M2 拆分: 站 [jksole] 专属代码。由 tools 生成; conf 于文件底部注册进 _common.SITES。

from . import _common as _C

import json
import time
import aggnet
from urllib.parse import urljoin
from bs4 import BeautifulSoup

from ._common import (
    _extract_brace_json,
    _int_views,
)

# ---------------- jksole(JK领域, 2026-08-14 破解) ----------------
# 完整记录见 docs/sites-notes.md jksole 节。
# 链路: 入口 jksoisni.buzz/go/ 是 JS 跳转页(子域混淆: 2 随机字符+日期码 →
#   {rand}{datecode}.jksolsotoday.buzz/gogo/ → 加权 links 广告联盟弹窗) —
#   **内容站本体 = MacCMS(Txmojia 模板), 任意通配子域/裸域均可直连**
#   (jksolsotoday.buzz 通配 DNS + 服务端不校验 Host, 实测裸域/随机子域全 200);
#   列表 /vodtype/{tid}-{p}/(30 卡/页, 实测 440 页零重叠, 尾页锚点可探总量);
#   卡片 li > a.mo-situ-pics[href="/vodplay/{id}-1-1/"](title 属性标题 +
#   data-original 懒加载封面 + .time 日期 + .view 播放量 "55475°C");
#   播放 = /vodplay/{id}-1-{ep}/ 内嵌 var player_data={...} JSON —
#   encrypt=0/trysee=0/points=0 全站免费, url=master m3u8 直链
#   (多码率, 标准 AES-128 HLS: key 独立域 hsckey.yzn6b.xyz 16B + IV 全零,
#   TS 分片域轮换 dpew.erlgnf.com/gazbe.gmttj.com, 无签名无防盗链 —
#   ExoPlayer 原生支持, 12h 缓存安全); 多集 = link_next 链式
#   (/vodplay/{id}-1-{ep+1}/, cap 20 集);
#   封面图床(picmeta2026.xyz / ki.dadi260522.top 每日轮换)对 urllib
#   TLS 指纹直接 RST(ConnectionReset)但浏览器/WebView 正常加载 —
#   App 前端直连显示, 无需 Python 抓图;
#   反爬: Cloudflare 前置但列表/详情 urllib 直连 200(无挑战),
#   无 18+ 确认页, 无登录墙, 无付费墙。
_JKS_BASE = "https://jksolsotoday.buzz"
_JKS_BASE_CACHE = {"ts": 0.0, "val": ""}


def _jks_base():
    """JK领域内容域: kv `jksole_base` 覆盖 > 默认 _JKS_BASE(内容域换新免重编译,
    同 aggnet._yznb_base; 5 分钟内存缓存, kv 换域即时跟随)。内容站服务端不校验
    Host(裸域/通配子域全 200) — 换域时 kv 写入新内容域, 播放/详情/urljoin 即时跟随。"""
    now = time.time()
    c = _JKS_BASE_CACHE
    if (
        c["val"] and now - c["ts"] < 300
    ):  # 【P3-2】5min memo(原 24h 使 kv 换域最长一天不生效)
        return c["val"]
    b = _JKS_BASE
    try:
        import aggstore

        v = (aggstore.get_kv("jksole_base", "") or "").strip()
        if v.startswith("http"):
            b = v.rstrip("/")
    except Exception:
        pass
    c["val"] = b
    c["ts"] = now
    return b


def parse_jksole_list(html):
    """JK领域列表解析: li 卡片(a.mo-situ-pics href=/vodplay/{id}-1-{ep}/)。
    字段: title 属性 / data-original 懒加载封面 / .view 播放量("55475°C" 去 °C)。
    30 卡/页, 卡片含 2 个同 href 锚点(封面+标题), 按 href 去重。"""
    soup = BeautifulSoup(html or "", "html.parser")
    items = []
    # 【2026-08-23 修复】卡片含 2 个同 href 锚点(封面锚无 title 文本 + 标题锚):
    # 旧逻辑先去重后验标题 — 封面锚先占去重位又因无标题被丢, 真实标题锚被
    # seen 挡掉 → 整卡丢失。改为先按 href 聚合全部锚点(title/cover/views 各取
    # 首个非空), 聚合完再判定入列。
    agg = {}  # href -> {"title","cover","views"}
    order = []
    for a in soup.select("a[href*='/vodplay/']"):
        href = (a.get("href") or "").strip()
        if not href.startswith("/vodplay/"):
            continue
        t = (a.get("title") or a.get_text(strip=True) or "").strip()
        cov = a.get("data-original") or a.get("data-background") or ""
        views = 0
        li = a.find_parent("li")
        if li:
            v = li.select_one(".view")
            if v:
                views = _int_views(v.get_text(strip=True))
        e = agg.get(href)
        if e is None:
            e = agg[href] = {"title": "", "cover": "", "views": 0}
            order.append(href)
        if not e["title"] and t:
            e["title"] = t
        if not e["cover"] and cov:
            e["cover"] = cov
        if not e["views"] and views:
            e["views"] = views
    for href in order:
        e = agg[href]
        title = e["title"]
        if not title:
            continue
        cover = e["cover"]
        # data-background 可能为 style 背景图, 仅保留 http(s)
        if cover and not cover.startswith("http"):
            cover = ""
        items.append(
            {
                "title": title,
                "views": e["views"],
                "duration": "",
                "cover": cover,
                "page_url": urljoin(_jks_base(), href),
                "tags": "",
                "section": "",
                "type": "video",
            }
        )
    return items


def _jks_player_data(html):
    """从详情页 HTML 提取平衡括号 JSON 的 player_data(转义 \\/ 还原)。"""
    seg = _extract_brace_json(html or "", "player_data")
    if not seg:
        return None
    try:
        return json.loads(seg.replace("\\/", "/"))
    except Exception:
        return None


def play_jksole(page_url):
    """播放解析: 详情页 player_data JSON → master m3u8 直链(全站免费)。
    多集 = link_next 链式抓取(每集一请求, cap 20 集) → videos 数组。
    直链无签名无防盗链(标准 AES-128 HLS, ExoPlayer 原生), 12h 缓存安全。"""
    # 【2026-12-16】首包冷连接实测可达 ~20s(见 notes): 15s 会在首包超时, 改 25s 单次
    data, code, _ = aggnet.http_get(page_url, timeout=25, retries=0, throttle=False)
    if code != 200 or not data:
        return {"direct_url": "", "play_type": "", "error": "详情页临时限流(code=0/网络), 请等几秒后重试; 多次失败请检查网络"}
    pd = _jks_player_data(data.decode("utf-8", "ignore"))
    if not pd:
        return {"direct_url": "", "play_type": "", "error": "未找到播放源"}
    url = (pd.get("url") or "").strip()
    if not url:
        return {"direct_url": "", "play_type": "", "error": "该视频无播放地址"}
    videos = [url]
    nxt = (pd.get("link_next") or "").strip()
    # 多集链式: link_next 形如 /vodplay/{id}-1-{ep+1}/(实测 1856024 系列 2 集链);
    # 链上单集失败本来就 break, retries 属白等 -> retries=0(与 yeshex 链同款提速)
    # (2026-08-15 G10): 链加墙钟预算 25s — 慢链(CF 抖动每页 10-15s)不至于
    # 把 enrich/preheat 拖住数分钟, 正常快页不受影响(2 集链约 1-3s)。
    # 【2026-08-26 P3 修复】链守卫放宽: 原 startswith("/vodplay/") 过严,
    # 站方 link_next 改绝对 URL 即静默断链(cap 1 集); urljoin 本身支持绝对 URL
    _t0 = time.time()
    while (
        nxt
        and (nxt.startswith("/vodplay/") or nxt.startswith("http"))
        and len(videos) < 20
        and time.time() - _t0 < 25
    ):
        d2, c2, _ = aggnet.http_get(
            urljoin(_jks_base(), nxt), timeout=12, retries=0, throttle=False
        )
        if c2 != 200 or not d2:
            break
        pd2 = _jks_player_data(d2.decode("utf-8", "ignore"))
        if not pd2:
            break
        u2 = (pd2.get("url") or "").strip()
        if not u2 or u2 in videos:
            break
        videos.append(u2)
        nxt = (pd2.get("link_next") or "").strip()
    return {"direct_url": videos[0], "play_type": "m3u8", "videos": videos, "error": ""}


_C.SITES["jksole"] = {
    "name": "JK领域",
    # 2026-08-14 破解(完整记录见 docs/sites-notes.md jksole 节):
    #   入口 jksoisni.buzz/go/ 是 JS 跳转页(日期动态子域混淆) — 内容站本体
    #   = MacCMS(Txmojia 模板), 裸域 jksolsotoday.buzz 直连 200(通配子域
    #   均可用, 服务端不校验 Host); 列表 /vodtype/{tid}-{p}/(30 卡/页,
    #   实测 440 页零重叠); 播放 = 详情页 player_data JSON url 字段
    #   master m3u8 直链(标准 AES-128 HLS, key 独立域+TS 分片域轮换,
    #   无签名无防盗链 — 12h 缓存安全, ExoPlayer 原生); 多集 link_next
    #   链式; 全站免费无付费墙; 封面图床对 urllib TLS 指纹 RST(浏览器直连 OK);
    #   分区 = 实测有内容的 22 个类型页(601/604/616 视频N区空列表已排除)
    "pages": [
        {"url": _jks_base() + "/vodtype/23-{p}/", "tag": "中文字幕"},
        {"url": _jks_base() + "/vodtype/35-{p}/", "tag": "国产精品"},
        {"url": _jks_base() + "/vodtype/57-{p}/", "tag": "日本有码"},
        {"url": _jks_base() + "/vodtype/58-{p}/", "tag": "日本无码"},
        {"url": _jks_base() + "/vodtype/602-{p}/", "tag": "日韩无码"},
        {"url": _jks_base() + "/vodtype/605-{p}/", "tag": "日韩精品"},
        {"url": _jks_base() + "/vodtype/606-{p}/", "tag": "欧美精品"},
        {"url": _jks_base() + "/vodtype/607-{p}/", "tag": "动漫精品"},
        {"url": _jks_base() + "/vodtype/608-{p}/", "tag": "自拍偷拍"},
        {"url": _jks_base() + "/vodtype/609-{p}/", "tag": "伦理影片"},
        {"url": _jks_base() + "/vodtype/611-{p}/", "tag": "人妻系列"},
        {"url": _jks_base() + "/vodtype/612-{p}/", "tag": "制服诱惑"},
        {"url": _jks_base() + "/vodtype/613-{p}/", "tag": "强奸乱伦"},
        {"url": _jks_base() + "/vodtype/614-{p}/", "tag": "AV明星"},
        {"url": _jks_base() + "/vodtype/615-{p}/", "tag": "SM重味"},
        {"url": _jks_base() + "/vodtype/617-{p}/", "tag": "巨乳系列"},
        {"url": _jks_base() + "/vodtype/618-{p}/", "tag": "颜射系列"},
        {"url": _jks_base() + "/vodtype/619-{p}/", "tag": "口交视频"},
        {"url": _jks_base() + "/vodtype/620-{p}/", "tag": "自慰系列"},
        {"url": _jks_base() + "/vodtype/423-{p}/", "tag": "麻豆资源"},
        {"url": _jks_base() + "/vodtype/424-{p}/", "tag": "麻豆视频"},
        {"url": _jks_base() + "/vodtype/437-{p}/", "tag": "香蕉传媒"},
        {"url": _jks_base() + "/vodtype/441-{p}/", "tag": "糖心Vlog"},
    ],
    "parse": parse_jksole_list,
    "play": play_jksole,
    "timeout": 20,  # Cloudflare 前置, 冷连接/慢窗口实测首连 20s(热连接 1s), 20s 覆盖
}
