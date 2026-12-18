# -*- coding: utf-8 -*-
# M2 拆分: 站 [mrds] 专属代码。由 tools 生成; conf 于文件底部注册进 _common.SITES。

from . import _common as _C

import re
import aggnet
from bs4 import BeautifulSoup

from ._common import (
    _cover_scheme_fix,
    _full,
    _loadbanner_cover,
)

# ---------------- mrds(DPlayer) ----------------
# 标题噪声(2026-08-15 实测): Mirages 主题卡片 <a> 包裹整个 post-card —
# a.get_text 会把 标题 + "热搜 HOT"角标 + 作者名(赛X) + "•2026 年 08 月 13 日" + 分类
# 全部拼进标题(DB 全部 mrds 行被污染, "…！赛利亚 •2026 年 08 月 10 日 •每日大赛, 声控ASMR")。
# 真实标题 = h2.post-card-title 直接文本(角标在子 div.wrap, 须排除)。
# 兜底(非卡片锚点)用 _mrds_title_clean 剥噪声。
_MRDS_TITLE_NOISE = re.compile(
    r"\s*(?:[^，。！!？?]{0,12}\s*HOT\s*)?"
    r"(?:赛[\u4e00-\u9fa5]{1,2}\s*)?"
    r"•?\s*\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日.*$"
)
def _mrds_title_clean(t):
    """剥离 mrds 标题噪声(角标/作者名/日期/分类)。真实标题含日期等不匹配, 原样保留。"""
    return _MRDS_TITLE_NOISE.sub("", t or "").strip(" \t•,，。")
def parse_mrds_list(html):
    soup = BeautifulSoup(html, "html.parser")
    items = []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        # mrds 真实帖子均为 /archives/ 格式; 纯数字页(如 /36811.html)是站内导流/导航帖
        if "/archives/" not in href:
            continue
        card = a.find_parent("article") or a.find_parent(["div", "li"])
        # 标题: h2.post-card-title 直接文本(角标/作者/日期/分类在子节点, 不混入)
        title = ""
        h2 = (card or a).select_one("h2.post-card-title")
        if h2 is not None:
            w = h2.select_one(".wrap")  # "热搜 HOT" 角标
            if w is not None:
                w.decompose()
            title = h2.get_text(" ", strip=True)
        if not title:
            title = _mrds_title_clean(a.get_text(" ", strip=True))
        if not title or len(title) < 4:
            continue
        if any(k in title for k in _MRDS_SKIP):
            continue
        href = _full(href, _mrds_base())
        # 外链导航(Tiktok成人等站外链接)不入库
        # 【2026-08-26 P1 修复】硬编码 "mrds.com"/"mrds" 字样过滤在 kv 换域后
        # 把全部条目判为外链丢弃 → 整站静默 0 条; 改与 _mrds_base() 当前 host 比对
        try:
            _mh = href.split("/")[2].split(":")[0].lower()
            _bh = (_mrds_base() or "").split("//")[-1].split("/")[0].lower()
            if not _mh or (_mh != _bh and not _mh.endswith("." + _bh)):
                continue
        except Exception:
            continue
        cover = ""
        if card:
            cover = _loadbanner_cover(str(card))
        img = a.find("img")
        if not cover and img:
            cover = img.get("data-src") or img.get("src") or ""
        # 【P2-C】协议相对 // 补全(否则被 _clean_cover 静默清空)
        cover = _cover_scheme_fix(cover)
        if not cover or cover.startswith("data:") or "/usr/themes/" in cover:
            cover = ""
        tags = []
        if card:
            for tm in card.select("a[href*='/category/']"):
                t = tm.get_text(strip=True)
                if t:
                    tags.append(t)
            if not tags:
                # Mirages 主题: 分类是纯文本 span(无 href, 曾导致 tags 恒空) —
                # 取 .post-card-info 里无 itemprop 的 span(有 itemprop 的是作者/日期)
                info = card.select_one(".post-card-info")
                if info is not None:
                    for sp in info.find_all("span"):
                        if sp.get("itemprop"):
                            continue
                        for ct in (sp.get_text(strip=True) or "").split(","):
                            ct = ct.strip()
                            if ct and ct not in tags:
                                tags.append(ct)
        items.append(
            {
                "title": title,
                "views": 0,
                "duration": "",
                "cover": cover,
                "page_url": href,
                "tags": ",".join(tags[:6]),
                "type": "video",
            }
        )
    seen, out = set(), []
    for it in items:
        if it["page_url"] not in seen:
            seen.add(it["page_url"])
            out.append(it)
    return out
_MRDS_SKIP = (
    "HiFans",
    "91短视频",
    "投稿",
    "合作",
    "招募",
    "关于",
    "下载",
    "APP",
    "首页",
    "归档",
    "标签",
    "直达",
    "导航",
    "联系",
    "棋牌",
    "赌博",
    "最新地址",
    "推荐浏览器",
    "@gmail",
    "vpn",
    "VPN",
)
def play_mrds(page_url):
    """mrds 播放解析: 详情页全部 DPlayer 播放源(合集帖多个 data-config -> videos 数组,
    与 enrich_detail 同一提取逻辑; 无 data-config 回退 JSON "url" 字段/页面正则)。
    G5(2026-08-15): 详情页 timeout=8/retries=0 — 死链/网络失败 8s 快速失败
    (默认 retries=1 最坏 2×8s+重试间隔 ≈17s, 用户点播等太久; 解析失败可由
    showNoDirect「重试解析」手动重试, 不自动重试)。"""
    data, code, _ = aggnet.http_get(page_url, timeout=8, retries=0)
    if code != 200 or not data:
        return {"direct_url": "", "play_type": "", "error": "详情页临时限流(code=403), 请等几秒后重试; 多次失败请换 VPN 节点"}
    txt = data.decode("utf-8", "ignore")
    videos = []
    # 多视频(合集): DPlayer 容器 data-config 里的 m3u8 全部提取(与 enrich 同一正则)
    for mcfg in re.finditer(r"data-config=([\"'])(.*?)\1", txt, re.S):
        c = mcfg.group(2).replace("\\/", "/")
        m3 = re.search(r"https?://[^\"'\s<>]+\.m3u8[^\"'\s<>]*", c, re.I)
        if m3:
            u = m3.group(0).replace("&amp;", "&")
            if u not in videos:
                videos.append(u)
    if not videos:
        # 回退: DPlayer JSON "url" 字段(斜杠双重转义 \\/), 全部提取
        for m in re.finditer(r'"url"\s*:\s*"([^"]*\.m3u8[^"]*)"', txt):
            u = m.group(1).replace("\\/", "/").replace("&amp;", "&")
            if u not in videos:
                videos.append(u)
        if videos:
            # h264 优先(部分帖双编码 video_h264/video_h265 并存, h265 兼容差)
            m2 = re.search(r'"video_h264"[^}]*"url"\s*:\s*"([^"]*\.m3u8[^"]*)"', txt)
            if m2:
                u0 = m2.group(1).replace("\\/", "/").replace("&amp;", "&")
                if u0 in videos:
                    videos.remove(u0)
                    videos.insert(0, u0)
    if not videos:
        m = re.search(r'url:\s*["\']([^"\']*\.m3u8[^"\']*)["\']', txt)
        if m:
            videos.append(m.group(1))
    if not videos:
        m = re.search(r"https?://[^\"'\s]+\.m3u8[^\"'\s]*", txt)
        if m:
            videos.append(m.group(0))
    if not videos:
        return {"direct_url": "", "play_type": "", "error": "未找到播放源"}
    return {
        "direct_url": videos[0],
        "play_type": "m3u8",
        "videos": videos,
        "error": "",
    }
_mrds_cleaned_nav = [False]
def _mrds_cleanup_nav(force=False):
    """一次性清理 mrds 导流/导航帖垃圾数据(用户反馈"部分视频打不开"根因之一):
    早期爬取把站内导流/导航帖(纯数字页 /172851.html 等, 非 /archives/ 路径 —
    "投稿求瓜/商务合作/原创招募/HiFans/91短视频/海角乱伦/Tiktok成人/51品茶" 等)当成
    视频入库, 列表可见但详情无播放源, 点击必失败("未找到播放源")。
    parse_mrds_list 已过滤(只收 /archives/), 此处清存量: 标记 deleted 进删除区
    (用户可手动恢复)。仅进程内执行一次; force=True 强制再跑(启动批处理用)。"""
    global _mrds_cleaned_nav
    if _mrds_cleaned_nav[0] and not force:
        return 0
    _mrds_cleaned_nav[0] = True
    n = 0
    try:
        import aggstore

        # id 游标分批扫描(mark_deleted 会改变 deleted=0 序列, OFFSET 分页会漂移漏行)
        last_id = 0
        while True:
            rows = aggstore.scan_videos(site="mrds", per=500, min_id=last_id)
            if not rows:
                break
            last_id = max((it.get("id") or 0) for it in rows)
            for it in rows:
                if it.get("deleted"):
                    continue  # 删除区行不二次清理(用户恢复的行保留, 防拉锯)
                pu = it.get("page_url") or ""
                if pu and "/archives/" not in pu:
                    try:
                        aggstore.mark_deleted(it["id"], True)
                        n += 1
                    except Exception:
                        pass
                    continue
                # 标题噪声清洗(2026-08-15): 老解析把 作者名+•日期+分类 混入标题;
                # upsert_videos 不更新已存在行的 title(预取不含 title 列) →
                # 刷新不会自愈, 必须原地清洗; 洗后同步重打标(标题变了 auto_tag 结果也变)
                try:
                    t = it.get("title") or ""
                    ct = _mrds_title_clean(t)
                    if ct and ct != t and len(ct) >= 4:
                        code = aggstore.extract_code(ct)
                        new_tags = aggstore.auto_tag(
                            ct, it.get("desc") or "", "", None, code
                        )
                        aggstore.update_video(it["id"], title=ct, tags=new_tags)
                        n += 1
                except Exception:
                    pass
    except Exception:
        pass
    return n

# ---------------- KV 化域名(2026-08-25 补齐, 仿 _qj_base 模式) ----------------
# 域名漂移时 call("kv_set",["<kv键>","https://新域"]) 免重编译换域;
# 5min memo; SITES 注册的 pages 绝对 URL 在模块导入时物化, kv 换域后重启进程全量生效。

_MRDS_BASE_DEFAULT = "https://mrds.com"
_MRDS_BASE_CACHE = {"ts": 0.0, "val": ""}


def _mrds_base():
    import time as _t

    now = _t.time()
    c = _MRDS_BASE_CACHE
    if c["val"] and now - c["ts"] < 300:
        return c["val"]
    b = _MRDS_BASE_DEFAULT
    try:
        import aggstore

        raw = (aggstore.get_kv("mrds_base", "") or "").strip()
        if raw.startswith("http"):
            b = raw.rstrip("/")
    except Exception:
        pass
    c["val"] = b
    c["ts"] = now
    return b


_C.SITES['mrds'] = (
{
        "name": "每日大赛",
        "pages": [
            {"url": _mrds_base() + "/", "tag": "最新"},
            {"url": _mrds_base() + "/category/mrds/", "tag": "每日大赛"},
            {"url": _mrds_base() + "/category/mtds/", "tag": "模特"},
            {"url": _mrds_base() + "/category/hjds/", "tag": "黑料"},
            {"url": _mrds_base() + "/category/ysds/", "tag": "影视"},
            {"url": _mrds_base() + "/category/ztds/", "tag": "主题大赛"},
            {"url": _mrds_base() + "/category/rstt/", "tag": "热搜吃瓜"},
            {"url": _mrds_base() + "/category/aijc/", "tag": "AI剧场"},
            {"url": _mrds_base() + "/category/xazd/", "tag": "校园学生"},
            {"url": _mrds_base() + "/category/blyp/", "tag": "必撸大赛"},
            {"url": _mrds_base() + "/category/fctg/", "tag": "反差泄密"},
            {"url": _mrds_base() + "/category/mhds/", "tag": "网红黑料"},
            {"url": _mrds_base() + "/category/lqdp/", "tag": "猎奇重口"},
            {"url": _mrds_base() + "/category/jdsj/", "tag": "AV看片"},
            {"url": _mrds_base() + "/category/mxwh/", "tag": "明星大赛"},
            {"url": _mrds_base() + "/category/smdh/", "tag": "动漫之家"},
            {"url": _mrds_base() + "/category/dypd/", "tag": "影视国漫"},
            {"url": _mrds_base() + "/category/czds/", "tag": "寸止挑战"},
            {"url": _mrds_base() + "/category/tgds/", "tag": "原创投稿"},
            {"url": _mrds_base() + "/category/omjp/", "tag": "欧美精品"},
            {"url": _mrds_base() + "/category/qwcs/", "tag": "全网参赛"},
            {"url": _mrds_base() + "/category/sjbq/", "tag": "世界杯区"},
        ],
        "parse": parse_mrds_list,
        "play": play_mrds,
    }
)

