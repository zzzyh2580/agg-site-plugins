# -*- coding: utf-8 -*-
# M2 拆分: 站 [91porn] 专属代码。由 tools 生成; conf 于文件底部注册进 _common.SITES。

from . import _common as _C

import re
import time
import urllib.error
import aggnet
from bs4 import BeautifulSoup

from ._common import (
    _clean_cover,
    _extract_91porn_pair,
    _full,
    _is_short_page,
)


# ---------------- 91porn.com(正片 strencode2) ----------------
def parse_91porn_list(html):
    """91porn 列表(两遍扫描, 反诱饵卡配对, 2026-08-13 专项破解):
    源站每页塞 ~44% 诱饵卡(同 viewkey 多卡、(标题,封面,playvthumb) 洗牌)。
    正确卡识别: ①href 的 c= token(正确卡恒为同一值, 诱饵卡另一值; 由"只出现一次
    的 key"自推导, token 轮换免疫)②playvthumb id == 封面 img id(正确卡恒等) ③首现兜底。"""
    soup = BeautifulSoup(html, "html.parser")
    cards, order = {}, []
    for a in soup.find_all("a", href=True):
        m = re.search(r"view_video\.php\?viewkey=([\w]+)", a["href"])
        if not m:
            continue
        key = m.group(1)
        cm = re.search(r"[?&]c=(\w+)", a["href"])
        c = cm.group(1) if cm else ""
        overlay = a.select_one(".thumb-overlay")
        pvt = (overlay.get("id") or "").replace("playvthumb_", "") if overlay else ""
        cover = ""
        for im in overlay.find_all("img") if overlay else a.find_all("img"):
            u = im.get("data-src") or im.get("src") or ""
            if (
                not u
                or "fans." in u
                or "logo" in u.lower()
                or "ad" in u.lower()
                or u.endswith(".gif")
            ):
                continue
            cover = u
            break
        t = a.select_one("span.video-title, .video-title, span[class*=title]")
        title = t.get_text(strip=True) if t else (a.get("title") or "91porn #" + key)
        card = a.find_parent(["div", "li"])
        duration, views = "", 0
        if card:
            d = card.select_one("span.duration")
            if d:
                duration = d.get_text(strip=True)
            vm = re.search(r"热度[：:]\s*([\d,]+)", card.get_text())
            if vm:
                views = int(vm.group(1).replace(",", ""))
        rec = {
            "c": c,
            "title": title,
            "cover": cover,
            "pvt": pvt,
            "duration": duration,
            "views": views,
            "pvt_ok": bool(pvt)
            and len(pvt) >= 4
            and pvt in cover,  # 短数字(如 12)在 URL 里子串误匹配过, 要求真实 id 长度
        }
        if key not in cards:
            cards[key] = []
            order.append(key)
        cards[key].append(rec)

    # 正确 token: 由无诱饵的 key(只出现 1 次)推导, 不写死值
    singles = [rs[0]["c"] for rs in cards.values() if len(rs) == 1 and rs[0]["c"]]
    good_c = ""
    if singles:
        cnt = {}
        for s in singles:
            cnt[s] = cnt.get(s, 0) + 1
        good_c = max(cnt.items(), key=lambda kv: kv[1])[0]

    items = []
    for key in order:
        rs = cards[key]
        pick = next((r for r in rs if good_c and r["c"] == good_c), None)
        if pick is None:
            pick = next((r for r in rs if r["pvt_ok"]), None)  # 兜底 1: pvt==img
        if pick is None:
            pick = rs[0]  # 兜底 2: 首现
        items.append(
            {
                "title": pick["title"],
                "views": pick["views"],
                "duration": pick["duration"],
                "cover": pick["cover"],
                "page_url": _full(
                    "view_video.php?viewkey=" + key, "https://91porn.com"
                ),
                "tags": "",
                "type": "video",
            }
        )
    return items


def _p91_expected_pid(page_url):
    """91porn 正确视频 id = 本地库封面缩略图 id(2026-08-15 S4 实测实锤):
    列表封面 URL 恒为 `{id}.rsc.cdn77.org/thumb/{pid}.jpg`, 与详情页正确视频的
    poster/mp4 pid 一致(WebView 抓取 4/4 命中); urllib 反爬给随机视频的 pid
    与封面恒不一致(18/18 mismatch)。这是唯一可靠信号, 取代 HEAD 大小判定。"""
    try:
        import aggstore

        vid = aggstore.find_by_url("91porn", page_url or "")
        if not vid:
            return ""
        cov = (aggstore.get_video(vid) or {}).get("cover") or ""
        m = re.search(r"/(\d+)\.jpg", cov)
        return m.group(1) if m else ""
    except Exception:
        return ""


def _p91_url_ok(u, timeout=6):
    """91porn 直链存活探测(Range 0-0 轻量, e= 过期/防盗链 403/410 判死)。
    仅发 Range 首字节, 不读 body — 同限速纪律(per-host 锁 + 最小间隔)。
    (2026-08-15 G4) timeout 10→6: 探测仅需首字节, 正常 0.1-0.5s; 失败路径
    每轮省 4s(桩测 4 轮失败链路 26.7s→~20s 内)。"""
    try:
        import urllib.request as _ur

        host = re.sub(r"^https?://([^/:]+).*", r"\1", u)
        with aggnet._SEM:
            lk = aggnet._host_lock(host)
            with lk:
                last = aggnet._LAST_REQ.get(host, 0)
                wait = aggnet._MIN_INTERVAL - (time.time() - last)
                if wait > 0:
                    time.sleep(wait)
                aggnet._LAST_REQ[host] = time.time()
        req = _ur.Request(
            u,
            method="GET",
            headers={
                "User-Agent": aggnet.UA_DESKTOP,
                "Referer": "https://91porn.com/",
                "Range": "bytes=0-0",
                "Accept": "*/*",
            },
        )
        r = aggnet._OPENER.open(req, timeout=timeout)
        r.close()
        return True
    except urllib.error.HTTPError:
        return False  # HTTPError 只在 4xx/5xx 抛出(200-299 恒不进此分支, 旧表达式恒 False 死代码)
    except Exception:
        return False


def _p91_url_expired(u, now=None):
    """91porn 直链签名本地过期判断(零网络, 2026-08-15 G4): e=/secure= 是**绝对
    过期时间戳**, now > ts 即死。命中过期的 URL 探测必然 403/410 — 直接跳过网络
    探测(省每轮 6s), 下一轮桥重抓拿新签名; 避免桩测见到的"旧签名 URL 每轮白探"。
    与 aggnet._sig_check 同语义, 此处做 play_91porn 循环内快速前置。"""
    if not u:
        return True
    now = now if now is not None else time.time()
    for pat in (r"[?&]e=(\d+)", r"secure=[^,]+,(\d+)"):
        m = re.search(pat, u)
        if m:
            try:
                if now > int(m.group(1)):
                    return True
            except Exception:
                pass
    return False


def _p91_candidate(html, expect_pid):
    """91porn 候选判定(2026-08-15 S4 重写, 取代纯 HEAD 大小门):
    ① expect_pid 已知(本地库封面, 恒有)时: pid == expect_pid 即接受 —
      正确视频无论文件大小都是正片(大小门曾放行随机 30-80MB 错片/误杀小正片);
    ② expect_pid 未知: 返回 (url, cover, title, pid) 由调用方跨轮重复判定兜底。
    返回 (url, cover, title, pid) 或 None。"""
    pid, url = _extract_91porn_pair(html)
    if not url:
        return None
    if expect_pid and pid != expect_pid:
        return None
    pm = re.search(r'poster="([^"]+?\.jpg)', html)
    cover = (pm.group(1).replace("&amp;", "&") if pm else "") or (
        ("https://1729130453.rsc.cdn77.org/thumb/%s.jpg" % pid) if pid else ""
    )
    tm = re.search(r"<title>([^<]+)</title>", html)
    title = tm.group(1).strip().replace(" - 91porn", "").strip() if tm else ""
    return url, cover, title, pid


def _p91_res(hit):
    """候选 (url, cover, title, pid) -> 解析结果 dict(封面/标题回写供列表纠错)"""
    url, cover, title, _pid = hit
    res = {"direct_url": url, "play_type": "mp4", "error": ""}
    if cover:
        res["cover"] = cover
    if title:
        res["real_title"] = title
    return res


def play_91porn(page_url):
    """91porn 正片解析(2026-08-15 S4 重写, 用户: 依旧无法播放 — 根治)。

    【2026-08-15 实测实锤(3 轮 18+ 详情页)】
    A. urllib 路径 = 反爬给**随机视频**: 18/18 次 pid 与列表封面 id 恒不一致,
       每次请求不同随机 pid(预览 1-17MB / 随机正片 30-80MB 混杂) — 旧"HEAD>=20MB
       判定"会把 30-80MB 的**随机错片**当正片返回(用户播放内容完全不对),
       小正片又会被误杀 — 大小门不可靠。
    B. WebView 桥(浏览器内核信任会话) = **正确视频**: 4/4 次 pid == 列表封面 id
       (如 1225034), e= 签名随页刷新 — 唯一可靠路径。
    C. e= 签名窗口实测 13-33 分钟(TTL 1500s + e= 超龄作废已覆盖)。
    D. 同 key 二次 urllib 抓取不再返回短页(旧 8916B 反爬已换随机源策略)。

    修复: 主判定 = **pid == 本地库封面 id**(唯一可靠信号); urllib 首抓 1 次
    (同 key 仅一次机会) + WebView 桥 4 轮, 每轮 pid 校验 + Range 0-0 存活探测;
    无封面数据时(罕见)跨轮重复 pid 兜底。"""
    expect_pid = _p91_expected_pid(page_url)
    first_page = ""
    try:
        data, code, _ = aggnet.http_get(
            page_url,
            headers={"Referer": "https://91porn.com/"},
            timeout=6,
            retries=0,
        )
    except Exception:
        data, code = b"", 0
    if code == 200 and data:
        first_page = data.decode("utf-8", "ignore")
        if expect_pid:  # urllib 首抓: 仅当有期望 pid 才采用(无封面时随机源无法分辨)
            hit = _p91_candidate(first_page, expect_pid)
            if hit and not _p91_url_expired(hit[0]) and _p91_url_ok(hit[0]):
                return _p91_res(hit)
        else:
            # 【2026-08-26 P2 修复】无期望 pid 时首抓不再白烧: 提取 pid 计入跨轮
            # 重复判定(原代码拿 HTML 不用 — "同 key 仅一次有效抓取"配额被纯浪费)
            _pid0, _url0 = _extract_91porn_pair(first_page)
            if _pid0 and _url0:
                _seen0 = {_pid0: 1}
            else:
                _seen0 = {}
    # 兜底: WebView 桥(浏览器内核信任会话 — 同 key 可多次抓取, 恒给正确视频;
    # 播放路径 _WV_PRIO 插队队首, 正常 3-4s/轮)
    seen = (
        dict(_seen0) if not expect_pid and code == 200 and data else {}
    )  # pid -> 出现次数(跨轮重复判定; 含 urllib 首抓种子)
    seen_html = {}  # pid -> 最近一次该 pid 的 html
    wv_empty = 0  # 【2026-08-23】桥空串轮计数(全空 = 抓取桥不可用, 归因不误报反爬)
    for _round in range(4):
        # 渐进等待(2026-08-22 深度优化): 首轮 2500ms 给足 JS 解码(strencode),
        # 短页轮 = 白耗 1.5s+桥往返; 后续轮 1500ms
        html = aggnet.webview_fetch(page_url, 2500 if _round == 0 else 1500, "")
        if not html:
            wv_empty += 1
        if _is_short_page(html, min_len=10000):
            continue  # 短页/空 = 该轮未给源, 继续下一轮
        pid2, url2 = _extract_91porn_pair(html)
        if not url2:
            continue
        if expect_pid:
            if pid2 == expect_pid:
                hit = _p91_candidate(html, expect_pid)
                if hit and not _p91_url_expired(hit[0]) and _p91_url_ok(hit[0]):
                    return _p91_res(hit)
            # 期望 pid 未命中: 记录本轮 pid, 全部轮次后无精确命中时
            # 用跨轮重复兜底(防本地封面数据陈旧/错误导致恒不匹配)
            seen[pid2] = seen.get(pid2, 0) + 1
            seen_html[pid2] = html
        else:
            # 无期望 pid(本地无封面, 罕见): 跨轮重复判定 — 正确视频重复出现,
            # 随机源 20+ 次零重复(2026-08-12 实测), 同 pid 见 2 次才接受
            if seen.get(pid2, 0) and not _p91_url_expired(url2) and _p91_url_ok(url2):
                hit = _p91_candidate(html, "")
                if hit:
                    return _p91_res(hit)
            seen[pid2] = seen.get(pid2, 0) + 1
            seen_html[pid2] = html
    # 有期望 pid 但 4 轮全部未精确命中(封面陈旧/随机源干扰): 跨轮重复 pid 兜底
    if expect_pid and seen:
        dup = [p for p, c in seen.items() if c >= 2]
        if dup:
            html = seen_html[dup[0]]
            hit = _p91_candidate(html, "")
            if hit and not _p91_url_expired(hit[0]) and _p91_url_ok(hit[0]):
                return _p91_res(hit)
    # 失败归因(区分结构性失效与反爬抖动, 不误报):
    if wv_empty >= 4:
        # 【2026-08-23】4 轮 webview_fetch 全为空串 = 抓取桥不可用(忙/未就绪),
        # 与"反爬抖动/源站失效"区分开(旧归因误导排查方向)
        return {
            "direct_url": "",
            "play_type": "",
            "error": "抓取桥不可用(App 内部 WebView 忙或未就绪), 请稍后重试",
        }
    if first_page and len(first_page) >= 10000:
        return {
            "direct_url": "",
            "play_type": "",
            "error": "91porn 反爬抖动(本次未取到正片), 可稍后重试或点「在源站打开」用浏览器观看",
        }
    return {
        "direct_url": "",
        "play_type": "",
        "error": "该视频在源站已失效(被删除或违规封禁), 可稍后重试或点「在源站打开」确认",
    }


# ---------------- 91porn 列表特例(2026-08-13 专项实测) ----------------
_P91_L = 37  # latest 池页数(实测: 每页 24 条, 37 页 868 条; 38+ 返回第 37 页内容)
_P91_T = 16  # top 池页数(实测: category=top&m=-1 热门榜, 动态 ~16 页 372 条, 与 latest 零重叠)


def _p91_pages(start, n):
    """91porn 页码轮换窗口: start 偏移映射到 (分区, 页码)。
    池布局: latest 1-37 页 + top 1-16 页, 窗口滚动遍历两池(不再永远只爬第 1 页)。"""
    out = []
    for i in range(int(n)):
        idx = (int(start) + i) % (_P91_L + _P91_T)
        if idx < _P91_L:
            out.append(("latest", idx + 1))
        else:
            out.append(("top", idx - _P91_L + 1))
    return out


def _p91_fetch_dates(n_days=1, cap=60):
    """91porn 日期搜索(search_result.php?search_type=date)按日抓取:
    单日 48-168 条(1-7 页), 与 latest/top 池零重叠 — 覆盖全站历史(数万条)。
    日期游标存 kv(p91_date, 与 _crawl_91porn_loop 同键), 每轮往前推 n_days 天。
    2026-08-14 新增: refresh_all/refresh_site 轮也推进日期枚举
    (此前仅持续爬取用 -> refresh_all 只能爬 latest/top 两池, 1240 条封顶后 0 新增)。"""
    import time as _t

    try:
        import aggstore
    except Exception:
        aggstore = None
    date = ""
    try:
        date = aggstore.get_kv("p91_date", "") or _t.strftime("%Y-%m-%d")
    except Exception:
        date = _t.strftime("%Y-%m-%d")
    out = []
    empty_days = (
        0  # 连续空日计数(血泪: 曾无条件推进, 源站历史断层时每轮白耗最多 21 空请求)
    )
    for _d in range(max(1, int(n_days or 1))):
        if len(out) >= max(1, cap):
            break
        if aggnet._CRAWL_STOP.is_set():
            break  # 用户停止: 日期间即时退出
        day_got = False
        day_broken = (
            False  # 【2026-08-23】cap 填满/用户停止中断当日: 不推进日期(剩余下轮续)
        )
        for pn in range(1, 8):  # 单日最多 ~7 页(实测 2026-08-10 = 168 条 7 页)
            if len(out) >= max(1, cap):
                day_broken = True
                break
            if aggnet._CRAWL_STOP.is_set():
                day_broken = True
                break  # 用户停止: 页间即时退出
            url = (
                "https://91porn.com/search_result.php?search_id=%s"
                "&search_type=date&min_duration=0&page=%d" % (date, pn)
            )
            try:
                data, code, _ = aggnet.http_get(
                    url, headers={"Referer": "https://91porn.com/"}, retries=1
                )
            except Exception:
                # 【2026-08-24】网络异常同失败日: 结束当日且不推进日期(下轮重试)
                day_broken = True
                break
            if code != 200 or not data:
                # 【2026-08-23 修复】单页失败结束当日(下轮从当日重试), 不再
                # continue 跳过后续页(旧逻辑把当日剩余页全丢)
                # 【2026-08-24】置 day_broken: 失败日不推进日期游标(kv 不写),
                # 否则"下轮从当日重试"的承诺从未兑现(旧逻辑照常推进次日)
                day_broken = True
                break
            items = []
            try:
                items = parse_91porn_list(data.decode("utf-8", "ignore"))
            except Exception:
                items = []
            if not items:
                # 【2026-08-24】区分"当天真到底"与"反爬短页"(~9KB video_missing
                # 模板, 91porn 惯例阈值 10000): 短页视为当日失败(day_broken)
                # 不推进日期; 正常长度但解析 0 条 = 当天页真空 -> 次日(原语义)
                if _is_short_page(data.decode("utf-8", "ignore"), 10000):
                    day_broken = True
                break  # 当天页空 -> 次日
            day_got = True
            for it in items:
                it["site"] = "91porn"
                it["cover"] = _clean_cover(it.get("cover") or "")
                it["section"] = "历史"
                it["extra_tags"] = it.get("tags") or ""  # 与 _fetch_page 一致性
            out.extend(items)
        if day_broken:
            break  # 当日未抓完(cap/停止): 游标停在当日, 下轮续爬不丢页
        if not day_got:
            empty_days += 1
            if empty_days >= 3:
                # 连续 3 空日(源站历史断层/改版): 暂停推进, 游标停在当前日
                # (与持续爬 empty_days≥5 自停语义一致; 下轮重试可自愈)
                break
        else:
            empty_days = 0
        try:
            dt = _t.strptime(date, "%Y-%m-%d")
            date = _t.strftime("%Y-%m-%d", _t.localtime(_t.mktime(dt) - 86400))
            aggstore.set_kv("p91_date", date)
        except Exception:
            break
    return out


def _fetch_91porn_list(limit=20, deep=False, start=0, n_win=2):
    """91porn 列表特例(2026-08-13 专项实测, 替代通用分区轮换):
    - v.php 的 category 参数全部无效(8/8 分区第 1 页与最新 100% 重叠)
      -> 分区轮换无意义, 真正的增量来源是**页码**+**日期搜索**;
    - latest 池 37 页(868 条) + top 池 ~16 页(372 条, 热门榜动态换新)互斥;
    - deep: 8 页窗口(从 start*8 偏移, 轮换覆盖两池); 非 deep: n_win 页窗口(start 偏移);
    - 日期搜索(search_type=date)覆盖全站历史: 非 deep 2 天/深爬 3 天
      (2026-08-14 新增: refresh_all 轮也推进日期枚举 — 此前日期枚举仅持续爬取,
      refresh_all 每轮只爬窗口页 -> 两池 1240 条封顶后 0 新增 = "增长慢"根因)。"""
    out = []
    n_win = max(1, int(n_win or 2))
    for sec, pn in _p91_pages(start, 8 if deep else n_win):
        if len(out) >= max(1, limit):
            break
        if aggnet._CRAWL_STOP.is_set():
            break  # 用户停止: 页间即时退出(91porn 页请求 2-8s)
        if sec == "latest":
            url = "https://91porn.com/v.php?page=%d" % pn
        else:
            url = (
                "https://91porn.com/v.php?category=top&m=-1&viewtype=basic&page=%d" % pn
            )
        data, code, _ = aggnet.http_get(
            url, headers={"Referer": "https://91porn.com/"}, retries=1
        )
        if code != 200 or not data:
            continue
        items = []
        try:
            items = parse_91porn_list(data.decode("utf-8", "ignore"))
        except Exception:
            items = []
        for it in items:
            it["site"] = "91porn"
            it["cover"] = _clean_cover(it.get("cover") or "")
            it["section"] = "最新" if sec == "latest" else "热门"
            it["extra_tags"] = (
                it.get("tags") or ""
            )  # 与 _fetch_page 一致性(upsert 读取不缺失)
            out.append(it)
    # 日期枚举(历史全量): 深爬 3 天/非深爬 2 天(2026-08-14 P2c: 原 2/1 天 —
    # 91porn 历史数万天, 每轮 1 天(168 条)覆盖太慢, refresh_all 每轮推进 2 天);
    # 窗口页已填满 limit 则跳过
    # (原逻辑 cap=max(1, limit-len) 为 0 时仍抓 1 页, 每轮白耗 1 个 91porn 请求)
    if len(out) < max(1, limit):
        n_days = 3 if deep else 2
        try:
            out.extend(_p91_fetch_dates(n_days, max(1, limit) - len(out)))
        except Exception:
            pass
    # (2026-08-14 P2c) 不截断: 已抓页游标已推进, 截断会丢数据(仅截断多余量)
    return out


def _crawl_91porn_loop(stop_after_empty=3, max_pages=0, limit=24):
    """91porn 持续爬(全站历史枚举): 日期搜索 search_result.php?search_type=date
    按发布日期逐日往前爬(单日 48-124 条, 2-6 页, 与 latest/top 池零重叠)。
    日期游标存 kv(p91_date), 断点续爬; 连续 5 天空页 = 历史断层, 自动停止。
    2026-08-14 P2c: 每轮 3 天(原 1 天/轮 — 历史数万天, 覆盖太慢)。"""
    import time as _t
    import aggstore

    date = aggstore.get_kv("p91_date", "") or _t.strftime("%Y-%m-%d")
    step = 0
    empty_days = 0
    while not aggnet._CRAWL_STOP.is_set():
        aggnet._prog2(cur_section="日期搜索", cur_page=step + 1, round=1)
        for _d in range(3):  # 每轮 3 天(游标每次 -1 天, 与 kv 一致)
            if aggnet._CRAWL_STOP.is_set() or empty_days >= 5:
                break
            day_got = 0
            day_broken = False  # 【P2-2】当日中断(cap/停止/HTTP 失败/反爬短页)
            for pn in range(1, 8):  # 单日最多 ~6 页(实测 2025-08-08 = 124 条 6 页)
                if aggnet._CRAWL_STOP.is_set():
                    day_broken = True
                    break
                url = (
                    "https://91porn.com/search_result.php?search_id=%s"
                    "&search_type=date&min_duration=0&page=%d" % (date, pn)
                )
                try:
                    data, code, _ = aggnet.http_get(
                        url, headers={"Referer": "https://91porn.com/"}, retries=1
                    )
                except Exception:
                    # 【P2-2】网络异常同失败日(_p91_fetch_dates 2026-08-24 同款)
                    day_broken = True
                    break
                if code != 200 or not data:
                    # 【P2-2】单页失败结束当日且不推进日期 — 旧逻辑 continue 跳过
                    # 后续页后日末照常推进次日 = 失败页内容永久丢失(与快速刷新
                    # 路径 2026-08-23 加固不同步的漏项)
                    day_broken = True
                    break
                items = []
                try:
                    items = parse_91porn_list(data.decode("utf-8", "ignore"))
                except Exception:
                    items = []
                if not items:
                    # 【P2-2】区分"当天真到底"与"反爬短页"(~9KB video_missing 模板,
                    # 惯例阈值 10000): 短页=反爬抖动不推进日期(旧逻辑解析 0 条一律
                    # 当天真空直接推进次日, 抖动一次烧一天游标 ≈48-168 条);
                    # 正常长度但解析 0 条 = 真空 -> 次日(原语义)
                    if _is_short_page(data.decode("utf-8", "ignore"), 10000):
                        day_broken = True
                    break
                for it in items:
                    it["site"] = "91porn"
                    it["cover"] = _clean_cover(it.get("cover") or "")
                    it["section"] = "历史"
                try:
                    n = aggstore.upsert_videos(items)
                except Exception:
                    n = 0
                day_got += len(items)
                aggnet._prog2(fetched=len(items), added=n, scanned=1)
                _t.sleep(0.3)
            if day_broken:
                break  # 当日未抓完: 游标(kv p91_date)停在当日, 下轮续爬不丢天
            if day_got:
                empty_days = 0
            else:
                empty_days += 1
                if empty_days >= 5:
                    aggnet._prog2(
                        hint="91porn 连续 %d 天空页, 历史断层, 自动停止" % empty_days
                    )
                    break
            dt = _t.strptime(date, "%Y-%m-%d")
            date = _t.strftime("%Y-%m-%d", _t.localtime(_t.mktime(dt) - 86400))
            aggstore.set_kv("p91_date", date)
            step += 1
        # (2026-08-14 P2c 修复) max_pages/empty_days 终止必须检查在 while 层 —
        # 曾只放在 for 内, break 只跳出 for, while 无限空转(实测持续爬挂死)
        if max_pages and step > max_pages:
            break
        if empty_days >= 5:
            break
    aggnet._prog2(
        running=False,
        hint="已停止" if aggnet._CRAWL_STOP.is_set() else "完成",
    )


_C.SITES["91porn"] = {
    "name": "91自拍",
    # 2026-08-13 专项实测: v.php 的 category 参数(rf/top/ori/hd/long/longer/mf/md)
    # 全部无效 — 8 个分区第 1 页与最新 100% 重叠(同一列表), 仅 top&m=-1 是真热门
    # (与最新池互斥零重叠)。真正的增量来源是页码轮换(见 _fetch_91porn_list):
    #   latest 池 37 页 868 条 + top 池 16+ 页 372 条(热门榜动态);
    #   日期搜索 search_result.php?search_type=date 覆盖全站历史(单日 48-124 条,
    #   与两池零重叠) — 持续爬取专用(见 _crawl_91porn_loop)。
    "pages": [
        {"url": "https://91porn.com/v.php?page={p}", "tag": "最新"},
        {
            "url": "https://91porn.com/v.php?category=top&m=-1&viewtype=basic&page={p}",
            "tag": "热门",
        },
    ],
    "parse": parse_91porn_list,
    "play": play_91porn,
    "headers": {"Referer": "https://91porn.com/"},
    "enrich": None,
    "default_tags": [],
}
