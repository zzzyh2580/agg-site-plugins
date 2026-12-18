# -*- coding: utf-8 -*-
# M2 拆分: 站 [18j] 专属代码。由 tools 生成; conf 于文件底部注册进 _common.SITES。

from . import _common as _C

import re
import aggnet
from bs4 import BeautifulSoup

from ._common import (
    _full,
    _og_cover_from_html,
)
from ._templates import kv_base

# ---------------- 18j ----------------
# 广告图床(首页 banner_video 广告卡实测 2026-08-15: 18link.vip 约炮 gif /
# alicdn 皇冠现金网投注 gif / xmshengchao 淘宝推广)
_18J_AD_IMG_HOSTS = ("18link.vip", "alicdn.com", "xmshengchao")
# 广告帖标题特征(外链约炮/博彩卡: 同城约炮/莞式/皇冠现金网/世界杯投注/首单包赔,
# 实测 li[data-nosnippet] 容器 + 外链 href, 标题词作第二道防线)
_18J_AD_TITLE_RE = re.compile(
    r"开户|投注|担保|直营|送\d+元|博彩|棋牌|注册送|同城约炮|莞式|皇冠现金网|世界杯.{0,8}投注|首单包赔",
    re.I,
)
def parse_18j_list(html):
    soup = BeautifulSoup(html, "html.parser")
    items = []
    seen = set()
    for a in soup.find_all("a", href=True):
        href = a["href"]
        m = re.search(r"/v/(\d+)", href)
        if not m or m.group(1) in seen:
            continue
        # 广告卡结构性过滤(实测): 源站约炮/博彩广告 li 带 data-nosnippet 属性,
        # 真实视频卡无此属性 — 不依赖标题关键词即可整卡剔除(第一道防线)
        li = a.find_parent("li")
        if li is not None and li.get("data-nosnippet") is not None:
            continue
        seen.add(m.group(1))
        href = _full(href, _j18_base())
        title = a.get("title") or a.get_text(strip=True) or "18J #" + m.group(1)
        if _18J_AD_TITLE_RE.search(title):
            continue
        # 封面: 取 vodlist_img 内真实封面(排除广告 gif/淘宝/外链图床)
        cover = ""
        vimg = a.select_one(".vodlist_img")
        for im in vimg.find_all("img") if vimg else a.find_all("img"):
            u = im.get("data-original") or im.get("data-src") or im.get("src") or ""
            if not u or u.startswith("data:"):
                continue
            if u.lower().split("?")[0].endswith(".gif"):
                continue
            if any(h in u for h in _18J_AD_IMG_HOSTS):
                continue
            cover = u
            break
        tags = []
        parent = a.find_parent(["li", "div", "section"])
        if parent:
            for tm in parent.select("a[href*='/tags/']"):
                t = tm.get_text(strip=True)
                if t and t not in tags:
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
def play_18j(page_url, _html=None):
    # _html 参数(2026-08-15 S7a): enrich 复用已抓详情页 → 点播放 0 请求秒开
    if _html is None:
        data, code, _ = aggnet.http_get(page_url)
        if code != 200 or not data:
            return {"direct_url": "", "play_type": "", "error": "详情页临时限流(code=403), 请等几秒后重试; 多次失败请换 VPN 节点"}
        txt = data.decode("utf-8", "ignore")
    else:
        txt = _html
    # 主图床 m3u8 优先(2026-08-15 实测详情页仅 1 个 m3u8 无预览混杂;
    # cdn202511 为 18j 视频主 CDN — 优先匹配防御未来页面混入广告/预览流;
    # m3u8 为恒定路径无签名, 12h 级缓存安全)
    m = re.search(
        r"https://m3u8\.cdn202511\.com[^\"'<>()\s]*\.m3u8[^\"'<>()\s]*", txt, re.I
    )
    if m:
        return {
            # 【2026-08-24】HTML 实体反转义(与下方 video src 分支一致):
            # 页面转义 &amp; 时带 query 的直链参数被截断/错传
            "direct_url": m.group(0).replace("&amp;", "&"),
            "play_type": "m3u8",
            "error": "",
            "cover": _og_cover_from_html(txt),
        }
    m = re.search(r'https?://[^"\'<>()\s]+\.m3u8[^"\'<>()\s]*', txt, re.I)
    if m:
        return {
            "direct_url": m.group(0).replace("&amp;", "&"),
            "play_type": "m3u8",
            "error": "",
            "cover": _og_cover_from_html(txt),
        }
    m = re.search(r'<video[^>]*src="([^"]+)"', txt)
    if m:
        return {
            # 【2026-08-23 修复】src 属性内 HTML 实体未反转义(&amp; → &),
            # 带 query 的 mp4 直链参数被截断/错传
            "direct_url": m.group(1).replace("&amp;", "&"),
            "play_type": "mp4",
            "error": "",
            "cover": _og_cover_from_html(txt),
        }
    return {"direct_url": "", "play_type": "", "error": "未找到播放源"}

# ---------------- KV 化域名(2026-12-15 改用共享模板 _templates.kv_base) ----------------
# 域名漂移时 call("kv_set",["18j_base","https://新域"]) 免重编译换域; 5min memo;
# SITES 注册的 pages 绝对 URL 在模块导入时物化, kv 换域后重启进程全量生效。
_J18_BASE_DEFAULT = "https://18j.tv"
_j18_base = kv_base(_J18_BASE_DEFAULT, "18j_base")


_C.SITES['18j'] = (
{
        "name": "18J",
        "pages": [
            {"url": _j18_base() + "/", "tag": "最新"},
            {"url": _j18_base() + "/tags/独家/", "tag": "独家"},
            {"url": _j18_base() + "/tags/福利姬/", "tag": "福利姬"},
            {"url": _j18_base() + "/tags/网爆吃瓜/", "tag": "网爆吃瓜"},
            {"url": _j18_base() + "/tags/约啪/", "tag": "约啪"},
            {"url": _j18_base() + "/tags/探花约炮/", "tag": "探花约炮"},
            {"url": _j18_base() + "/tags/强暴/", "tag": "强暴"},
            {"url": _j18_base() + "/tags/酒店/", "tag": "酒店"},
            {"url": _j18_base() + "/t/1/", "tag": "国产"},
            {"url": _j18_base() + "/t/2/", "tag": "日韩"},
            {"url": _j18_base() + "/t/3/", "tag": "欧美"},
            {"url": _j18_base() + "/t/4/", "tag": "伦理"},
            {"url": _j18_base() + "/t/41/", "tag": "成人AI"},
            {"url": _j18_base() + "/t/5/", "tag": "动漫"},
            {"url": _j18_base() + "/t/6/", "tag": "另类"},
            {"url": _j18_base() + "/label/hot/by/time/", "tag": "热门榜"},
        ],
        "parse": parse_18j_list,
        "play": play_18j,
    }
)

