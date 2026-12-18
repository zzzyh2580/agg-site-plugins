# -*- coding: utf-8 -*-
# M2 拆分: 站 [91cg1] 专属代码。由 tools 生成; conf 于文件底部注册进 _common.SITES。

from . import _common as _C

import re
import aggnet
from bs4 import BeautifulSoup

from ._common import (
    _cover_scheme_fix,
    _full,
    _is_ad_post,
    _loadbanner_cover,
)


# ---------------- 91cg1 / 51cg1(同构) ----------------
def _clean_cg_title(t):
    """清洗 91cg1/51cg1 标题: 截断源站噪声后缀。实测(2026-08-15)尾部噪声形态:
    ①"热搜 HOT台北娜娜 •2026 年 08 月 14 日 •今日吃瓜, 必吃大瓜, 投稿求瓜"
      (热搜+昵称 + 日期 + 分区标签列表, 整串混入卡片锚点文本);
    ②"HOT/HOT+数字"、纯时间戳、"【xx】" 旧形态。
    循环逐层截断(至多 4 层)直到尾部无噪声; 仅匹配**尾部** — re.search 全局
    匹配会把标题中间的 HOT/日期误截断。热搜 单独出现(无 HOT 跟随)不截,
    避免误伤标题正文含"热搜"字样的场景。"""
    t = (t or "").strip()
    for _ in range(4):
        m = re.search(
            r"(?:•\s*\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日.*|热搜\s*HOT\s*\S+.*|HOT\s*\d*|HOT|\d{4}[-/]\d{2}[-/]\d{2}(?:\s+\d{2}:\d{2})?|【[^】]{1,20}】)\s*$",
            t,
            re.I,
        )
        if not m or m.start() == 0:
            break
        t = t[: m.start()].strip()
    return t.strip("·|,，。 ")


def _parse_cg_list(html, base, min_title=4):
    soup = BeautifulSoup(html, "html.parser")
    items = []
    seen = (
        set()
    )  # 【2026-08-23 修复】页内按 page_url 去重(同帖标题/图片双锚点曾重复入列表)
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if "/archives/" not in href:
            continue
        title = _clean_cg_title(a.get_text(strip=True))
        if not title or len(title) < min_title:
            continue
        if _is_ad_post(title):
            continue
        href = _full(href, base)
        # 【2026-08-25 P1 修复】51cg1/91cg1 子域归一(对齐 PC sites.py:785-790):
        # 站方 href 可能是 www.51cg1.com / m.51cg1.com / 51cg1.com 三种,
        # 不归一会导致 upsert 视为新行 → dedupe 双卡 / 库涨倍
        # 【2026-08-26 P2 修复】归一域从 base 参数动态派生(kv 换域后仍生效,
        # 原硬编码 (51cg1|91cg1).com 在 kv 迁移到新域时失效复现双卡)
        try:
            _bhost = base.split("//")[-1].split("/")[0].lower()
            if _bhost.startswith("www."):
                _bhost = _bhost[4:]
            _esc = re.escape(_bhost)
            href = re.sub(
                r"^https?://(?:m\.|www\.)(%s)/" % _esc,
                lambda mm: base.rstrip("/") + "/",
                href,
                count=1,
            )
        except Exception:
            pass
        if href in seen:
            continue
        seen.add(href)
        card = a.find_parent("article") or a.find_parent(["div", "li"])
        cover = ""
        if card:
            cover = _loadbanner_cover(str(card))
        img = a.find("img")
        if not cover and img:
            cover = img.get("data-src") or img.get("src") or ""
        # 【P2-C】协议相对 // 补全(否则被 _clean_cover 静默清空)
        cover = _cover_scheme_fix(cover)
        if cover.startswith("data:"):
            cover = ""
        tags = []
        if card:
            for tm in card.select("a[href*='/category/']"):
                t = tm.get_text(strip=True)
                if t:
                    tags.append(t)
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
    return items


def parse_91cg1_list(html):
    return _parse_cg_list(html, _cga_base(), 5)


def parse_51cg1_list(html):
    return _parse_cg_list(html, _cgb_base(), 4)


def _play_m3u8_mp4(page_url):
    data, code, _ = aggnet.http_get(page_url)
    if code != 200 or not data:
        return {"direct_url": "", "play_type": "", "error": "详情页临时限流(code=403), 请等几秒后重试; 多次失败请换 VPN 节点"}
    txt = data.decode("utf-8", "ignore").replace("\\/", "/")
    m = re.search(r'https?://[^"\'<>\s]+\.m3u8[^"\'<>\s]*', txt, re.I)
    if m:
        return {"direct_url": m.group(0), "play_type": "m3u8", "error": ""}
    m = re.search(r'https?://[^"\'<>\s]+\.mp4[^"\'<>\s]*', txt, re.I)
    if m:
        return {"direct_url": m.group(0), "play_type": "mp4", "error": ""}
    return {"direct_url": "", "play_type": "", "error": "未找到播放源"}


def _cg_play_videos(page_url):
    """51cg1/91cg1 详情页全部播放源: DPlayer 容器 data-config 里的 m3u8(合集帖多个)。
    返回 (videos, cover, err); 无则 videos=[] + err 原因。
    G2 提速(2026-08-15): throttle=False — 播放解析是用户点击时刻最高优先级,
    不被同 host 列表抓取/其他请求的 per-host 限速(0.4s)排队拖慢;
    cover = 详情页 og:image 顺带提取(零额外请求, parse_play 回写缺封面条目)。
    【2026-12-16】WAF 风控加固: 默认请求 403/超时后, 再用 Mobile UA + 同源 Referer
    重试一次(真机 VPN 出口下 WP 站常见 UA/Referer 校验), 并返回具体 HTTP 错误。"""
    data, code, _ = aggnet.http_get(page_url, timeout=15, retries=0, throttle=False)
    if code != 200 or not data:
        data, code, _ = aggnet.http_get(
            page_url,
            timeout=12,
            retries=0,
            throttle=False,
            referer=page_url,
            headers={
                "User-Agent": aggnet.UA_MOBILE,
                "Accept-Language": "zh-CN,zh;q=0.9",
            },
        )
    if code != 200 or not data:
        return [], "", "详情页请求失败(HTTP %s)" % (code or 0)
    html = data.decode("utf-8", "ignore").replace("\\/", "/")
    videos = []
    for mcfg in re.finditer(r"data-config=([\"'])(.*?)\1", html, re.S):
        m3 = re.search(r"https?://[^\"'\s<>]+\.m3u8[^\"'\s<>]*", mcfg.group(2), re.I)
        if m3:
            # 【2026-08-23 修复】属性内 &amp; 反转义(mrds 同款先例), 去重按还原后比较
            u3 = m3.group(0).replace("&amp;", "&")
            if u3 not in videos:
                videos.append(u3)
    if not videos:
        m = re.search(r'https?://[^"\'<>\s]+\.m3u8[^"\'<>\s]*', html, re.I)
        if m:
            videos.append(m.group(0).replace("&amp;", "&"))
    if not videos:
        m = re.search(r'https?://[^"\'<>\s]+\.mp4[^"\'<>\s]*', html, re.I)
        if m:
            videos.append(m.group(0).replace("&amp;", "&"))
    if not videos:
        return [], _cg_cover_from_html(html), "详情页无播放源(可能改版或被风控拦截)"
    return videos, _cg_cover_from_html(html), ""


def _cg_cover_from_html(html):
    """91cg1/51cg1 详情页 og:image 封面提取(parse_play 回写缺封面条目用, 零额外网络)。
    返回 URL 或 ""。"""
    try:
        for pat in (
            r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)',
            r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']',
        ):
            m = re.search(pat, html)
            if m:
                u = m.group(1).replace("&amp;", "&")
                # 复用 aggnet._og_cover_ok(2026-08-15 G2): 过滤主题占位图
                # (/usr/themes/ 等站点资源路径 + 图标/占位关键词), 真实图床 URL 放行
                if u.startswith("http") and aggnet._og_cover_ok(u):
                    return u
    except Exception:
        pass
    return ""


def _cg_play_type(v0):
    """【2026-08-23 新增】_cg_play_videos 三级兜底可产出 mp4, play_type 按
    videos[0] 扩展名判定(旧硬编码 m3u8 使 mp4 直链被当 HLS 解析黑屏;
    参照 play_wocaose 写法)。"""
    return "m3u8" if ".m3u8" in v0 else ("mp4" if ".mp4" in v0 else "m3u8")


def play_91cg1(page_url):
    videos, cover, err = _cg_play_videos(page_url)
    if not videos:
        return {"direct_url": "", "play_type": "", "error": err or "未找到播放源"}
    return {
        "direct_url": videos[0],
        "play_type": _cg_play_type(videos[0]),
        "videos": videos,
        "cover": cover,
        "error": "",
    }


def play_51cg1(page_url):
    videos, cover, err = _cg_play_videos(page_url)
    if not videos:
        return {"direct_url": "", "play_type": "", "error": err or "未找到播放源"}
    return {
        "direct_url": videos[0],
        "play_type": _cg_play_type(videos[0]),
        "videos": videos,
        "cover": cover,
        "error": "",
    }


# ---------------- KV 化域名(2026-08-25 补齐, 仿 _qj_base 模式; 双域 91cg1/51cg1) ----------------

_CGA_BASE_DEFAULT = "https://www.91cg1.com"
_CGA_BASE_CACHE = {"ts": 0.0, "val": ""}
_CGB_BASE_DEFAULT = "https://51cg1.com"
_CGB_BASE_CACHE = {"ts": 0.0, "val": ""}


def _cga_base():
    import time as _t

    now = _t.time()
    c = _CGA_BASE_CACHE
    if c["val"] and now - c["ts"] < 300:
        return c["val"]
    b = _CGA_BASE_DEFAULT
    try:
        import aggstore

        raw = (aggstore.get_kv("91cg1_base", "") or "").strip()
        if raw.startswith("http"):
            b = raw.rstrip("/")
    except Exception:
        pass
    c["val"] = b
    c["ts"] = now
    return b


def _cgb_base():
    import time as _t

    now = _t.time()
    c = _CGB_BASE_CACHE
    if c["val"] and now - c["ts"] < 300:
        return c["val"]
    b = _CGB_BASE_DEFAULT
    try:
        import aggstore

        raw = (aggstore.get_kv("51cg1_base", "") or "").strip()
        if raw.startswith("http"):
            b = raw.rstrip("/")
    except Exception:
        pass
    c["val"] = b
    c["ts"] = now
    return b


_C.SITES["51cg1"] = {
    "name": "51CG1",
        # 【2026-08-26 爬取优化】显式超时(原 None=默认 8s, 显式化便于按站调优)
        "timeout": 8,
    "pages": [
        {"url": _cgb_base() + "/", "tag": "最新"},
        {"url": _cgb_base() + "/category/wpcz/", "tag": "今日吃瓜"},
        {"url": _cgb_base() + "/category/xsxy/", "tag": "学生校园"},
        {"url": _cgb_base() + "/category/whhl/", "tag": "网红黑料"},
        {"url": _cgb_base() + "/category/rdsj/", "tag": "热门大瓜"},
        {"url": _cgb_base() + "/category/cbdj/", "tag": "AI成人短剧"},
        {"url": _cgb_base() + "/category/mrds/", "tag": "每日大赛"},
        {"url": _cgb_base() + "/category/thjx/", "tag": "探花精选"},
        {"url": _cgb_base() + "/category/mrdg/", "tag": "吃瓜榜单"},
        {"url": _cgb_base() + "/category/bkdg/", "tag": "必看大瓜"},
        {"url": _cgb_base() + "/category/ysyl/", "tag": "看片娱乐"},
        {"url": _cgb_base() + "/category/lldd/", "tag": "伦理道德"},
        {"url": _cgb_base() + "/category/gcjq/", "tag": "国产剧情"},
        {"url": _cgb_base() + "/category/whhj/", "tag": "网黄合集"},
        {"url": _cgb_base() + "/category/snsn/", "tag": "骚男骚女"},
        {"url": _cgb_base() + "/category/whmx/", "tag": "明星黑料"},
        {"url": _cgb_base() + "/category/hwcg/", "tag": "海外吃瓜"},
        {"url": _cgb_base() + "/category/rrcg/", "tag": "人人吃瓜"},
        {"url": _cgb_base() + "/category/jpll/", "tag": "软萌甜妹"},
        {"url": _cgb_base() + "/category/qubk/", "tag": "吃瓜看戏"},
        {"url": _cgb_base() + "/category/zzs/", "tag": "51涨知识"},
    ],
    "parse": parse_51cg1_list,
    "play": play_51cg1,
}

_C.SITES["91cg1"] = {
    "name": "91CG1",
        # 【2026-08-26 爬取优化】显式超时(原 None=默认 8s, 显式化便于按站调优)
        "timeout": 8,
    "pages": [
        {"url": _cga_base() + "/", "tag": "最新"},
        {"url": _cga_base() + "/category/zxcghl/", "tag": "今日吃瓜"},
        {"url": _cga_base() + "/category/sstp/", "tag": "实时偷拍"},
        {"url": _cga_base() + "/category/bcdg/", "tag": "必吃大瓜"},
        {"url": _cga_base() + "/category/whhl/", "tag": "网红黑料"},
        {"url": _cga_base() + "/category/mxhl/", "tag": "明星黑料"},
        {"url": _cga_base() + "/category/qwys/", "tag": "社会奇闻"},
        {"url": _cga_base() + "/category/mrds/", "tag": "每日大赛"},
        {"url": _cga_base() + "/category/zdtop/", "tag": "91周榜"},
        {"url": _cga_base() + "/category/ydtop/", "tag": "91月榜"},
        {"url": _cga_base() + "/category/gcwh/", "tag": "网黄合集"},
        {"url": _cga_base() + "/category/rsdg/", "tag": "最高点赞"},
        {"url": _cga_base() + "/category/lpsd/", "tag": "深夜撸片"},
        {"url": _cga_base() + "/category/hjll/", "tag": "海角乱伦"},
        {"url": _cga_base() + "/category/91th/", "tag": "91探花"},
        {"url": _cga_base() + "/category/crdm/", "tag": "成人动漫"},
        {"url": _cga_base() + "/category/zptp/", "tag": "自拍偷拍"},
        {"url": _cga_base() + "/category/aikj/", "tag": "明星AI"},
        {"url": _cga_base() + "/category/mjmsjb/", "tag": "体育直播"},
    ],
    "parse": parse_91cg1_list,
    "play": play_91cg1,
}
