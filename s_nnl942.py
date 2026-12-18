# -*- coding: utf-8 -*-
# M2 拆分: 站 [nnl942] 专属代码。conf 于文件底部注册进 _common.SITES。

from . import _common as _C

import base64
import json
import re
import time

import aggnet
from urllib.parse import urljoin, urlparse, parse_qs, unquote

from ._common import (
    _clean_cover,
    _is_ad_post,
)

# ---------------- nnl942(私拍成人) ----------------
# 2026-12-08 破解(完整记录见 docs/sites-notes.md nnl942.top 节):
#   base64 整页混淆 SSR(xsg-base64-v2: document.write((fn)("B64")) → 标准 base64
#   → UTF-8, 比 yeshex 简单无需反转义; 首页/分类/详情三页型全部混淆, parse/play
#   内部必须先解码); 源站 nnl942.top 国内直连 200, 无 CF 挑战无登录墙;
#   列表 = /category/{cid}.html?page=N(24 卡/页, 裸 URL 即 page=1, ?page=N 分页
#   实测零重叠; 首页 /?page=N 同样有效); 卡片 article.xai-card → a.xai-card-link
#   (href=/video/{id}.html 绝对 URL) + .xai-thumb img(明文 webp 封面, src 直给) +
#   h3 标题 + p "分类 / 日期";
#   播放 = 详情页 schema.org VideoObject.embedUrl → ?src=<URL编码 master m3u8> →
#   解码得 https://2612.lajiao2026.com/{date}/{code}/index.m3u8;
#   两级 HLS(master → /1500kb/hls/index.m3u8 media 列表) ExoPlayer 原生;
#   明文 HLS 无加密(#EXT-X-KEY:METHOD=NONE)无防盗链(无 UA/带 UA/带 Referer 全
#   200, Range→206); m3u8 无短签名(路径=日期+hash, 默认长缓存安全, 不进
#   _SHORT_SIG_TTL); 全站免费无付费墙; 无多集。
#   ⚠ 封面图床 webp.cdnimg983690.com PC urllib 直连实测 RST(10054, NanoVPN 未运行
#   无法归因指纹墙 vs 区域封锁) — App 前端封面 WebView 直连优先(Chromium TLS 通常
#   能过), Python img() 兜底失败灰底占位(与 zks01 图床同模式, 已知上限)。
_NNL_BASE = "https://www.nnl942.top"
_NNL_BASE_CACHE = {"ts": 0.0, "val": _NNL_BASE}


def _nnl_base():
    """站点基域：kv `nnl942_base` 可覆盖（换域免重编译；改完重启 App 生效），5 分钟内存缓存。
    源站换域时：set_kv('nnl942_base','https://新域') 即可，不用改代码。"""
    now = time.time()
    if now - _NNL_BASE_CACHE["ts"] < 300:
        return _NNL_BASE_CACHE["val"]
    val = _NNL_BASE
    try:
        import aggstore

        v = (aggstore.get_kv("nnl942_base", "") or "").strip().rstrip("/")
        if v.startswith("http"):
            val = v
    except Exception:
        pass
    _NNL_BASE_CACHE["ts"] = now
    _NNL_BASE_CACHE["val"] = val
    return val
# 混淆 payload: document.write((fn)("B64")) — 标准 base64 字符集, >=200 字符阈值
# 排除 lianmeng runtime 等短 b64 URL 片段误匹配(实测三页型 payload 42-66KB)
_NNL_OBF_RE = re.compile(r'\}\)\("([A-Za-z0-9+/=]{200,})"\)')
# ld+json script 块(JSON 稳健解析路径用)
_NNL_LDJSON_RE = re.compile(
    r'<script type="application/ld\+json"[^>]*>(.*?)</script>', re.S
)


def _nnl_unobf(html):
    """xsg-base64-v2 整页混淆解码: 提取 document.write 的 b64 payload → 标准
    base64 解码(补 padding) → UTF-8 HTML。未混淆/解码失败/解码结果非 HTML 原样返回
    (防御: 站方若改回明文页或 payload 结构变化, 调用方拿到的仍是可用文本)。"""
    if not html:
        return html
    m = _NNL_OBF_RE.search(html)
    if not m:
        return html
    try:
        b64 = m.group(1)
        d = base64.b64decode(b64 + "=" * (-len(b64) % 4)).decode(
            "utf-8", "replace"
        )
    except Exception:
        return html
    head = d[:2000].lower()
    if "<html" in head or "<!doctype" in head:
        return d
    return html


def _nnl_src_from_embed(embed):
    """embedUrl → m3u8: /players/.../index.html?src=<URL编码m3u8>&poster=...&v=...
    parse_qs 自动 unquote; 非 http/无 .m3u8 返回空(脏数据防御)。"""
    if not embed:
        return ""
    try:
        qs = parse_qs(urlparse(embed).query)
    except Exception:
        return ""
    src = (qs.get("src") or [""])[0].strip()
    if src.startswith("http") and ".m3u8" in src:
        return src
    return ""


def _nnl_m3u8_from_html(html):
    """解码后详情页 HTML → master m3u8 直链(纯解析, 零网络)。
    路径 1: JSON ld+json VideoObject.embedUrl(稳健, json.loads 已处理 \\u0026 转义);
    路径 2: 正则直抽 embedUrl/src(JSON 解析失败兜底)。"""
    for m in _NNL_LDJSON_RE.finditer(html):
        try:
            data = json.loads(m.group(1))
        except Exception:
            continue
        objs = data if isinstance(data, list) else [data]
        for o in objs:
            if not isinstance(o, dict):
                continue
            if o.get("@type") == "VideoObject":
                src = _nnl_src_from_embed(o.get("embedUrl") or "")
                if src:
                    return src
    m = re.search(r'"embedUrl"\s*:\s*"([^"]+)"', html)
    if m:
        src = _nnl_src_from_embed(
            m.group(1).replace("\\u0026", "&").replace("\\/", "/")
        )
        if src:
            return src
    m = re.search(r'[?&]src=(https?[^"\'&\s]+\.m3u8[^"\'&\s]*)', html)
    if m:
        return unquote(m.group(1))
    return ""


def parse_nnl942_list(html):
    """列表解析(首页/分类页通用): 混淆解码 → article.xai-card 卡片
    (href 视频 URL / h3 标题 / img 明文 webp 封面)。封面 // 协议相对补全
    (_clean_cover 丢弃非 http)。无播放量/时长字段(源站卡片不含)。"""
    html = _nnl_unobf(html)
    items = []
    seen = set()
    for art in re.finditer(
        r'<article class="xai-card">(.*?)</article>', html, re.S
    ):
        chunk = art.group(1)
        ma = re.search(r'<a class="xai-card-link" href="([^"]+)"', chunk)
        if not ma:
            continue
        href = ma.group(1)
        mid = re.search(r"/video/(\d+)\.html", href)
        if not mid or mid.group(1) in seen:
            continue
        seen.add(mid.group(1))
        mt = re.search(r"<h3[^>]*>(.*?)</h3>", chunk, re.S)
        title = re.sub(r"<[^>]+>", "", mt.group(1)).strip() if mt else ""
        if not title or _is_ad_post(title):
            continue
        mi = re.search(r'<img[^>]+src="([^"]+)"', chunk)
        cover = mi.group(1) if mi else ""
        if cover.startswith("//"):
            cover = "https:" + cover
        elif cover.startswith("/"):
            cover = urljoin(_nnl_base(), cover)
        cover = _clean_cover(cover)
        items.append(
            {
                "title": title,
                "views": 0,
                "duration": "",
                "cover": cover,
                "page_url": href
                if href.startswith("http")
                else urljoin(_nnl_base(), href),
                "tags": "",
                "section": "",
                "type": "video",
            }
        )
    return items


def play_nnl942(page_url):
    """播放解析: 详情页(混淆解码) → VideoObject.embedUrl → src → master m3u8
    直链。明文 HLS 两级列表 ExoPlayer 原生, 无防盗链, 全站免费, m3u8 无短签名。
    源站国内直连快(无 CF/无加密 API), timeout 20s 足够(前端 45s 兜底窗内)。"""
    data, code, _ = aggnet.http_get(page_url, retries=0, timeout=20)
    if code != 200 or not data:
        if code == 403:
            # 2026-12-16: 源站改为 JS 人机滑块挑战(返回 403 挑战页), 无头请求/WebView 均无法跳过;
            # 提示用户用前端「在源站打开」在可见 WebView 内手动完成滑块
            return {
                "direct_url": "",
                "play_type": "",
                "error": "源站启用了人机滑块验证(HTTP 403)，无法自动解析；请点「在源站打开」完成验证后观看",
            }
        return {
            "direct_url": "",
            "play_type": "",
            "error": "详情页获取失败(code=%s), 请等几秒后重试" % code,
        }
    h = _nnl_unobf(data.decode("utf-8", "ignore"))
    url = _nnl_m3u8_from_html(h)
    if not url:
        return {"direct_url": "", "play_type": "", "error": "未找到播放源"}
    return {"direct_url": url, "play_type": "m3u8", "videos": [url], "error": ""}


_C.SITES["nnl942"] = {
    "name": "私拍成人",
    # 2026-12-08 破解(完整记录见 docs/sites-notes.md nnl942.top 节):
    #   base64 整页混淆 SSR, 国内直连可达; 分类 /category/{cid}.html?page=N
    #   (24 卡/页零重叠, 实测 450 国产自拍 2892+ 页); 播放 = 详情页 embedUrl
    #   src 解码 master m3u8(明文两级 HLS, ExoPlayer 原生); 全站免费无多集。
    #   timeout=10: 国内直连秒级, 且避开 _fetch_page slow 分支(timeout>10 →
    #   retries=2 白等); 播放路径 play_nnl942 内 http_get timeout=20 单独给。
    #   保新锚点: 首页 /?page=1(tag 含"最新"触发 _is_latest_anchor → 恒抓前
    #   2 页保新; ?page=N 首页实测有效, _page_url 568 行 ?page=\d+ 替换分支
    #   零改动 _common.py); 8 分类覆盖 国产/日韩/欧美/动漫/字幕 各大类。
    "pages": [
        {"url": _nnl_base() + "/?page=1", "tag": "最新"},
        {"url": _nnl_base() + "/category/450.html?page=1", "tag": "国产自拍"},
        {"url": _nnl_base() + "/category/451.html?page=1", "tag": "日韩无码"},
        {"url": _nnl_base() + "/category/452.html?page=1", "tag": "AV明星"},
        {"url": _nnl_base() + "/category/453.html?page=1", "tag": "欧美极品"},
        {"url": _nnl_base() + "/category/454.html?page=1", "tag": "动漫精品"},
        {"url": _nnl_base() + "/category/455.html?page=1", "tag": "中文字幕"},
        {"url": _nnl_base() + "/category/490.html?page=1", "tag": "绝美少女"},
        {"url": _nnl_base() + "/category/494.html?page=1", "tag": "童颜巨乳"},
    ],
    "parse": parse_nnl942_list,
    "play": play_nnl942,
    "headers": {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    },
    "timeout": 10,
}
