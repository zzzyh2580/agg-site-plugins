# -*- coding: utf-8 -*-
# M2 拆分: 站 [jvlook] 专属代码。由 tools 生成; conf 于文件底部注册进 _common.SITES。

from . import _common as _C

import base64
import hashlib
import json
import re
import time
import urllib.parse
import urllib.request
import aggnet
from urllib.parse import urljoin

from ._common import (
    _clean_cover,
    _clean_desc_text,
    _dur_sec_to_str,
    _fresh_urls,
)

# ---------------- jvlook(中文大全, 全加密 API 纯 Python 直连) ----------------
# 破解(2026-08-13 报告实测, 替代 WebView 点击链路):
#   主机 zdap.gkquu.cn:4438/zd/ — GET + 签名头 + AES-128-CBC 响应(手动 CBC, 仿 wocaose)
#   token=GUID(每次启动随机); sign=MD5(ts_ms + GUID + nonce + "@1243asd31**21#").toUpperCase()
#   nonce 16 位随机, 字符集 "ABCDEFGHJKMNPQRSTWXYZabcdefhijkmnprstwxyz2345678"
#   头: token/sign/timestamp(ms)/nonce/url=jvlook.com + Referer/Origin=jvlook.com
#   响应 returnData = AES-128-CBC(key="mh_aes=19@#$@%@#" 16B, iv="5e1y6w452uqw9jq8" 16B) → JSON
#   2026-08-13 实测(用户反馈"内容不相关"): sp/getVideoDynamicList(动态视频流,total 18357)
#     与 sp/getPicDynamicList(动态图集,total 12898) 是站内"微密圈/岛遇趣岛/秘语空间"等
#     博主平台(getPlateList: 铁粉空间/微密圈/岛遇趣岛/秘语空间/私域圈/遇糖圈/幻宇星球)的
#     付费博主动态流(图床 ziyuanquan.ybxzk33o1.top/weimiquan /daoyuqudao), 与 jvlook
#     网站自身(plate1-4 卡片)内容无关 → 已移除。
#   jvlook 网站自身内容数据源(实测确认, 与网页 plate1-4 卡片同源):
#     sp/getDayLovelyList(无参随机 20 条 = 首页"猜你喜欢/换一批", 反复调用累积去重,
#       实测 30 次调用 453 unique) — 主源
#     sp/getShortVideoData(无参 20 条 = 短视频分区, 同构字段) — 辅助
#     sp/getTabList → plateId 映射: 4=短视频(/plate1) 5=长视频(/plate2) 6=AV(/plate3)
#       7=动漫(/plate4) 8=热门爽剧(/plate5) 9=网红专区(/dynamic1) 16=绅士专区(/dynamic2)
#     sp/getVideoDetail({plateId, videoId}) — 详情(播放解析兜底, 与动态 detailId 不同)
#   item 字段: videoId(7 位)/videoTitle/videoCover/videoUrlOne(直链, video.twimg.com
#     amplify_video/{19位}/pl/{hash}.m3u8?tag=N 或 mp4)/videoDes/plateId/duration/nickName
#   → 直链直接入库 images.videos(实测 200 可拉)
_JV_HOST = "https://zdap.gkquu.cn:4438/zd/"
_JV_HOST_CACHE = {"ts": 0.0, "val": ""}


def _jv_host():
    """jvlook API 基址(kv 覆盖 > 默认): 域名漂移时 call("kv_set",
    ["jvlook_base","https://新域/"]) 免重编译换域(仿 _qj_base 模式, 2026-08-25
    补齐)。5min memo; 覆盖值须以 / 结尾的完整 API 前缀。"""
    now = time.time()
    c = _JV_HOST_CACHE
    if c["val"] and now - c["ts"] < 300:
        return c["val"]
    b = _JV_HOST
    try:
        import aggstore

        v = (aggstore.get_kv("jvlook_base", "") or "").strip()
        if v.startswith("http"):
            b = v if v.endswith("/") else v + "/"
    except Exception:
        pass
    c["val"] = b
    c["ts"] = now
    return b


_JV_KEY = b"mh_aes=19@#$@%@#"  # AES-128 key(16B)
_JV_IV = b"5e1y6w452uqw9jq8"  # IV(16B)
_JV_SALT = "@1243asd31**21#"
_JV_NONCE_CHARS = "ABCDEFGHJKMNPQRSTWXYZabcdefhijkmnprstwxyz2345678"
_JV_GUID = ""
_JVLIST_JS = (
    "JSON.stringify(Array.from(document.querySelectorAll('div.movie')).map(function(m){"
    "var img=m.querySelector('img');var titleEl=m.querySelector('h3');"
    "var durEl=m.querySelector('.duration');"
    "return {t:titleEl?titleEl.textContent.trim():'',"
    "img:img?(img.getAttribute('data-src')||img.src):'',"
    "d:durEl?durEl.textContent.trim():''};}))"
)


def _jv_guid():
    """jvlook 会话 token: 随机 GUID, 进程生命周期内稳定"""
    global _JV_GUID
    if not _JV_GUID:
        import uuid

        _JV_GUID = str(uuid.uuid4()).upper()
    return _JV_GUID


_JV_LOGIN_TS = [0.0]  # 上次 userLogin 成功时间(进程内冷却, 见 _jv_login)


def _jv_login(force=False):
    """设备注册登录(2026-08-23 站方新增强制, 播放/列表全挂根因):
    未调过 userLogin 的 GUID 调任何接口一律 returnValue=998「您访问的页面不存在」。
    网页端真实流程(Playwright 抓包实锤): 先 POST /zd/user/userLogin
    (body 明文 JSON {"channel":"default_zh1","deviceCode":<guid>,"source":"2"},
    sign 头与 GET 同款; Content-Type: application/json), 响应 returnData AES 解密
    含 uid/userName(游客自动注册), 之后同一 GUID 作 token 全部接口放行。
    进程内 10 分钟冷却防重复登录; force=True 用于 998 后强制重登。"""
    import random as _r
    import time as _t
    import urllib.request

    if not force and time.time() - _JV_LOGIN_TS[0] < 600:
        return True
    guid = _jv_guid()
    nonce = "".join(_r.choice(_JV_NONCE_CHARS) for _ in range(16))
    ts = str(int(_t.time() * 1000))
    sign = (
        hashlib.md5((ts + guid + nonce + _JV_SALT).encode("utf-8")).hexdigest().upper()
    )
    url = _jv_host() + "user/userLogin"
    req = urllib.request.Request(
        url,
        data=json.dumps(
            {"channel": "default_zh1", "deviceCode": guid, "source": "2"}
        ).encode(),
        method="POST",
        headers={
            "token": guid,
            "sign": sign,
            "timestamp": ts,
            "nonce": nonce,
            "url": "jvlook.com",
            "Content-Type": "application/json",
        },
    )
    try:
        data, code, _h = aggnet._http_req(url, req, 15)
        ok = False
        if code == 200 and data:
            try:
                obj = json.loads(data.decode("utf-8", "ignore"))
                ok = bool(obj.get("returnData"))
            except Exception:
                ok = False
        if ok:
            _JV_LOGIN_TS[0] = _t.time()
        return ok
    except Exception:
        return False


def _jv_api(path, params):
    """jvlook 加密 API: GET + sign 头 → 响应 AES-128-CBC 解密(手动 CBC, 仿 woc)。
    失败抛异常由调用方处理。
    (2026-08-23 修复) 站方新增强制设备注册: 先 _jv_login(), 响应 returnValue==998
    (= 会话未注册/失效)时 force 重登一次并重试本请求。"""
    import random as _r
    import time as _t

    def _req():
        guid = _jv_guid()
        nonce = "".join(_r.choice(_JV_NONCE_CHARS) for _ in range(16))
        ts = str(int(_t.time() * 1000))
        sign = (
            hashlib.md5((ts + guid + nonce + _JV_SALT).encode("utf-8"))
            .hexdigest()
            .upper()
        )
        qs = urllib.parse.urlencode(params)
        hdrs = {
            "token": guid,
            "sign": sign,
            "timestamp": ts,
            "nonce": nonce,
            "url": "jvlook.com",
            "Referer": "https://jvlook.com/",
            "Origin": "https://jvlook.com",
        }
        data, code, _ = aggnet.http_get(
            _jv_host() + path + "?" + qs, headers=hdrs, retries=1
        )
        if code != 200 or not data:
            raise RuntimeError("jv api %s -> %s" % (path, code))
        return json.loads(data.decode("utf-8", "ignore"))

    _jv_login()
    obj = _req()
    if obj.get("returnValue") == 998:
        _jv_login(force=True)
        obj = _req()
    rd = obj.get("returnData") or ""
    if not rd:
        raise RuntimeError(
            "jv api %s -> %s(%s)"
            % (path, obj.get("returnValue"), (obj.get("msg") or "")[:40])
        )
    plain = aggnet._woc_aes_dec(_JV_KEY, base64.b64decode(rd), _JV_IV)
    return json.loads(plain.decode("utf-8", "ignore"))


def parse_jvlook_list(data):
    """jvlook 列表(WebView js_expr 提取的 JSON, 仅 API 全失败时兜底)"""
    try:
        cards = json.loads(data) if isinstance(data, str) else (data or [])
    except Exception:
        return []
    items = []
    for c in cards:
        t = (c.get("t") or "").strip()
        # "Watch video" 是卡片占位标题(网页卡片同款), 无实际意义 — 过滤掉,
        # 避免产生一屏同标题垃圾卡(用户反馈"重复"实锤源头之一)。
        # 兼容混合格式 "0:07:03 Watch video 小兔子乖乖"(时长+占位+昵称):
        # 先提取时长(混合格式标题带时长, 剥掉占位词后就没了), 再剥离
        # 时长与占位词, 剩余昵称作标题; 剥完为空则跳过。
        dur = ""
        m2 = re.search(r"(\d+:\d{2}(?::\d{2})?)", t)
        if m2:
            dur = m2.group(1)
        t = re.sub(r"^\s*\d+:\d{2}(?::\d{2})?\s+", "", t)
        if t.lower() == "watch video":
            continue
        # 【2026-08-26 P3 修复】占位词清洗加结构守卫: 原 re.sub 无条件剥离
        # "watch video" — 合法英文标题("Couple watch video together")被误剥;
        # 仅当剥离后仍保留原标题主体(长度 >= 一半)才采用, 否则放弃改写
        _t_clean = re.sub(r"(?i)\bwatch video\b\s*", "", t).strip()
        if len(_t_clean) >= max(4, len(t) // 2):
            t = _t_clean
        if len(t) < 4:
            continue
        img = c.get("img") or ""
        m = re.search(r"amplify_video_thumb/(\d+)", img)
        if not m:
            continue
        vid = m.group(1)
        items.append(
            {
                "title": t[:80],
                "views": 0,
                "duration": dur,
                "cover": img,
                "page_url": "https://jvlook.com/video/" + vid,
                "tags": "中文大全",
                "type": "video",
            }
        )
    return items


_JV_PLATE_NAMES = {
    "4": "短视频",
    "5": "长视频",
    "6": "AV",
    "7": "动漫",
    "8": "热门爽剧",
    "9": "网红专区",
    "16": "绅士专区",
}
# 动态流(微密圈/岛遇趣岛等博主平台)图床域名 — 已移除的数据源, 用于清理存量脏数据
_JV_DYN_COVER_HOSTS = (
    "ziyuanquan.ybxzk33o1.top",
    "weimiquan",
    "daoyuqudao",
    "daoyuqudau",
    "yutang",
    "huanzhu",
)
_jv_cleaned_old = False


def _jv_cleanup_old_dynamic(force=False):
    """一次性清理: 旧 getVideoDynamicList/getPicDynamicList 抓入的博主动态流数据
    (封面在 ziyuanquan 等博主图床, 与 jvlook 网站自身内容无关 — 用户反馈"内容不相关"),
    标记 deleted 进删除区。仅进程内执行一次(模块标志); force=True 强制再跑(启动批处理用)。"""
    global _jv_cleaned_old
    if _jv_cleaned_old and not force:
        return 0
    _jv_cleaned_old = True
    n = 0
    try:
        import aggstore

        # 分批取(per 上限 500)。注意: 处理中 mark_deleted 会改变 deleted=0 序列,
        # OFFSET 分页会漂移漏行 → 用 id 游标推进(按 id 排序, 处理过的 id 不再出现)。
        last_id = 0
        while True:
            rows = aggstore.scan_videos(site="jvlook", per=500, min_id=last_id)
            if not rows:
                break
            last_id = max(it.get("id") or 0 for it in rows)
            for it in rows:
                # 跳过删除区行(用户手动恢复的行不再二次清理, 防拉锯)
                if it.get("deleted"):
                    continue
                cov = (it.get("cover") or "").lower()
                title = (it.get("title") or "").strip()
                # ① 动态流脏数据(ziyuanquan 图床)
                if (
                    any(h in cov for h in _JV_DYN_COVER_HOSTS)
                    and "amplify_video_thumb" not in cov
                ):
                    try:
                        aggstore.mark_deleted(it["id"], True)
                        n += 1
                    except Exception:
                        pass
                    continue
                # ② "Watch video" 占位标题(旧 WebView 抓取/PC 种子带入, 无实际标题,
                # 用户反馈"重复"实锤源头之一 — 116 条同标题垃圾卡)。两种形态:
                #   纯占位 "Watch video"(无标题意义) → 标记 deleted 进删除区(用户可恢复);
                #   混合格式 "0:07:03 Watch video 小兔子乖乖"(时长+占位+昵称, 旧 WebView
                #   抓取把卡片 t 文本整段当标题) → 剥离时长与占位词, 保留昵称为标题
                #   (昵称=视频作者, 与 _jv_lovely_item 回退语义一致, 非垃圾)。
                # 【2026-08-23 修复】此块曾整体缩进在 for 循环外(批内只检查最后一行),
                # 现移入循环体: 每行都走到 case② 清理逻辑
                tv = title.lower()
                if "watch video" in tv:
                    clean = re.sub(r"^\s*\d+:\d{2}(?::\d{2})?\s+", "", title)
                    clean = re.sub(r"(?i)\bwatch video\b\s*", "", clean).strip()
                    if len(clean) >= 2:
                        try:
                            aggstore.set_video_title(it["id"], clean[:80])
                            n += 1
                        except Exception:
                            pass
                    else:
                        try:
                            aggstore.mark_deleted(it["id"], True)
                            n += 1
                        except Exception:
                            pass
    except Exception:
        pass
    return n


def _jv_lovely_item(v, seen):
    """jvlook 网站自身内容映射(getDayLovelyList/getShortVideoData 同构字段):
    videoId(7 位)/videoTitle/videoCover/videoUrlOne(直链)/videoDes/plateId/duration。
    直链直接入库 images.videos; 分区 plateId → 分区名(tag)。"""
    vid = str(v.get("videoId") or "").strip()
    if not vid or vid in seen:
        return None
    t = (v.get("videoTitle") or "").strip()
    # "Watch video" 是卡片占位标题(网页卡片同款), 回退昵称(网页同样显示 nickName)
    if len(t) < 2 or t.lower() == "watch video":
        t = (v.get("nickName") or v.get("videoActor") or "").strip()
    if len(t) < 2:
        return None
    seen.add(vid)
    # 直链: videoUrlOne 优先(实测 200 可拉, m3u8 或 mp4), 回退 Two/Three
    u = ""
    for k in ("videoUrlOne", "videoUrlTwo", "videoUrlThree"):
        uu = (v.get(k) or "").strip()
        if uu.startswith("http"):
            u = uu
            break
    cover = v.get("videoCover") or ""
    plate = str(v.get("plateId") or "").strip()
    pname = _JV_PLATE_NAMES.get(plate, "")
    tags = "中文大全" + (("," + pname) if pname else "")
    vtag = (v.get("videoTag") or "").strip()
    if vtag and vtag not in tags:
        tags += "," + vtag[:10]
    images = {}
    if u:
        images["videos"] = [u]
    des = (v.get("videoDes") or "").strip()
    if des and len(des) > 10:
        # 广告/引流行过?网盘/??网址??
        des = _clean_desc_text(des)
    cover = _clean_cover(cover)
    # 【2026-08-29 用户"明明有图却不显示封面"实锤根因】st2dc 图床已恢复
    # (PC+VPN 双路实测 200 + 真 JPEG 157KB; 2026-08-15 的 404 结论过时) —
    # 移除置空逻辑, 恢复 jvlook 全量封面。存量空 cover 行由 enrich 补。
    # 【P3-6】时长格式归一: API duration 字段若给整数秒(裸数字)则转 MM:SS
    # (mogu/yznb 同类 API 同款处理), 已是 MM:SS/H:MM:SS 形态原样保留 —
    # 双格式防御, 免"卡片时长显示 302 裸数字"
    _dv = v.get("duration") or ""
    if isinstance(_dv, (int, float)):
        _dv = _dur_sec_to_str(_dv)
    elif isinstance(_dv, str) and _dv.strip().isdigit():
        _dv = _dur_sec_to_str(int(_dv.strip()))
    return {
        "site": "jvlook",
        "title": t[:80],
        "views": 0,
        "duration": _dv,
        "cover": cover,
        "page_url": "https://jvlook.com/video/%s?pId=%s" % (vid, plate),
        "type": "video",
        "tags": tags,
        "extra_tags": tags,
        "images": images,
        "desc": (des or "")[:2000],
        "section": pname,
    }


# jvlook 分区目录(getLabelVideoList, 2026-08-14 实测新增主源):
# plateId+labelId 定位分区, page 参数真分页(实测 4+ 页零重叠; 前 1-3 页是
# 热门洗牌块(重复 ~29/30), 靠 upsert 去重吸收)。
# 池量: AV(plate6 label6 热门)=328,968 / 动漫(7,11)=18,561 / 长视频(5,5)=10,000
#       / 短视频(4,2 最新)=10,000 / 短剧(8,28)=2,500 — 合计 ~37 万条
#       (此前主源 getDayLovelyList 随机池仅 ~450 条封顶 = "增长慢"根因)。
# 直链结构(2026-08-15 实测实锤, 播放校验分型依据): s3.jehih2z.xyz 的 m3u8
# 是**完整 VOD 播放列表**(61KB/4144 行直接列分片 + #EXT-X-KEY AES-128 相对路径,
# 无 #EXT-X-STREAM-INF), 非多码率 master — _jv_url_ok 必须按此分型校验,
# 旧"子流必须含 #EXTM3U"假设把首分片 .ts 当子流 -> 误判死链 -> 播放全挂。
_JV_LABELS = (
    (6, "AV", 6),
    (7, "动漫", 11),
    (5, "长视频", 5),
    (4, "短视频", 2),
    (8, "短剧", 28),
)


def _jv_label_pages(
    plate_id, label_id, start_pg, n_pg, cap, seen=None, fresh_gate=False
):
    """getLabelVideoList 分区目录逐页抓取: 返回 (items, ended, failed, got_pages)。
    ended=True = 越过目录尾部(空页) -> 调用方分区游标回 1 重扫(保证新发内容优先)。
    failed=True = 有页网络失败(重试 1 次仍败) -> 游标只推进已成功页数(该页下轮
    重试; 旧逻辑照推全窗口使失败页永久丢失)。seen 由调用方跨页传递(前 1-3 页
    热门洗牌块 29/30 重复, 页码去重减轻 upsert 压力; 但实际每页新增 seen 后第
    2-3 页重复条目全部进 out)。
    fresh_gate=True: 第 2 页起查库判新旧, 连续 2 页零新增提前止损(S4 特例站
    增量感知 — 盲抓整个窗口才发现全是旧的)。"""
    out = []
    if seen is None:
        seen = set()
    ended = False
    failed = False
    got_pages = 0
    stale = 0
    for pn in range(int(start_pg), int(start_pg) + int(n_pg)):
        if len(out) >= cap:
            break
        if aggnet._CRAWL_STOP.is_set():
            break  # 用户停止: 页间即时退出(refresh_all/refresh_full 每站线程)
        j = None
        page_failed = False
        for _try in (1, 2):  # 网络抖动重试 1 次(血泪: 曾静默跳页致数据缺口)
            try:
                j = _jv_api(
                    "sp/getLabelVideoList",
                    {"plateId": plate_id, "labelId": label_id, "page": pn, "size": 25},
                )
                break
            except Exception:
                j = None
                page_failed = True
                if _try == 1 and not aggnet._CRAWL_STOP.is_set():
                    time.sleep(1.0)
        if j is None:
            failed = True
            break  # 【B6a】失败即停: 不再跳页推进游标(该页下轮原位重试)
        d = j.get("videoList") or []
        if not d:
            ended = True
            break
        got_pages += 1
        page_items = []
        for v in d:
            it = _jv_lovely_item(v, seen)
            if it:
                page_items.append(it)
            if len(out) + len(page_items) >= cap:
                break
        out.extend(page_items)
        if fresh_gate and pn > start_pg:
            _nf = _fresh_urls("jvlook", page_items)
            # 【2026-08-29 监测实锤】AV 洗牌块页 98% 重复 — 新增占比 <20% 也视为
            # 洗牌块纯重复, 立即止损(旧: 连续 2 页全零才停, 洗牌块夹 1-2 条新就永不停)。
            if _nf == 0 or (page_items and _nf * 5 < len(page_items)):
                stale += 1
                if stale >= 1:
                    break
            else:
                stale = 0
    return out, ended, failed, got_pages


def _jv_fetch_list(limit=20, deep=False):
    """jvlook 列表(加密 API, 替代 WebView):
    主源(2026-08-14) = getLabelVideoList 分区目录分页爬取(全站 ~37 万条,
    游标 kv jv_p{plateId} 持久化, 每轮从上次页码继续不重扫; 页码空=目录尾部,
    游标回 1 重扫);
    辅助 = getDayLovelyList 随机池(首页"猜你喜欢", 保新帖)+ getShortVideoData。
    2026-08-13 修复: 移除 getVideoDynamicList/getPicDynamicList(微密圈/岛遇趣岛
    博主动态流, 与 jvlook 网站内容无关 — 用户反馈"内容不相关"实锤)。
    全 API 失败回退 WebView 首页提取(浏览器内核兜底)。
    2026-08-14 P2c 提速(实测对比):
    ①分区并行: 5 分区目录页 + 随机池/短视频 同轮并发(ThreadPoolExecutor 6 路,
      per-host 0.25s 起步间隔由 http_get 兜底, 实测 12 请求串行 12-20s → 并行 3.5s);
    ②cap 截断修复(慢因实锤): 原 cap=max(limit,40) 使第 1 分区 2 页即满,
      其余 4 分区游标永不推进(refresh_site/持续爬 limit=20-30 下只爬 AV 分区,
      AGENTS 记录的"每轮 2 页/分区 ≈280 条"从未生效) — 改每分区完整抓
      n_pg 页, 全部返回不截断(截断会丢弃游标已推进页的已抓数据), 所有分区
      每轮均推进, 每轮实际入库 = 5 分区 × 2 页 ≈ 250 条(深爬 6 页 ≈ 900 条)。
    【P3-1】start 参数删除(2026-08-24): 收下从未使用(真实游标 = 函数内
      jv_p{plateId} 分区键), 外层 crawlc_jvlook_0 读写一并清理。"""
    _jv_cleanup_old_dynamic()
    out = []
    seen = set()
    n_pg = 6 if deep else 2  # 每分区每轮页数(深爬 6 页 ≈ 150 条/分区)
    _dl0 = aggnet._dl_ts()  # A4: 并行 worker 继承父线程爬取预算
    try:
        import aggstore
    except Exception:
        aggstore = None

    def _part_job(plate_id, label_id):
        """单分区游标页抓取(worker 线程): 返回该分区本轮 items。
        页数完整抓取(不因全局 cap 中途截断 — 曾导致后 4 分区游标卡死),
        每分区上限 n_pg*30(页容量 30)保证结束语义不变。"""
        aggnet._set_deadline_ts(_dl0)
        cur = 1
        try:
            cur = int(aggstore.get_kv("jv_p%d" % plate_id, "1") or 1)
        except Exception:
            cur = 1
        seen = set()  # 分区内跨页共享(热门洗牌块页间重复去重)
        try:
            items, ended, failed, got_pages = _jv_label_pages(
                plate_id, label_id, cur, n_pg, n_pg * 30, seen=seen, fresh_gate=True
            )
        except Exception:
            return []
        try:
            # 【B6a/S4 2026-08-23】三态游标: 越目录尾回 1 重扫; 有失败页只推进
            # 已成功页数(该页下轮原位重试, 不再永久丢失); 正常按窗口宽推进。
            # 【S4】fresh_gate 已在函数内提前止损(连续 2 页零新增)。
            # 【P2-4】止损/cap 截断场景 got_pages<n_pg: 只按实际抓到的页数推进
            # (下一轮从首个未抓页起步 — 旧满窗宽跳进使止损点~窗口尾之间未请求
            # 的页被永久越过, 洗牌块全旧≠更深时序页全旧)。正常整窗完成时
            # got_pages==n_pg 与旧逻辑等价; 失败页路径(原 elif failed 分支)
            # got_pages 同样只计成功页, 行为不变; 首页前被停止(got_pages=0)
            # 则原地不动(停止不丢位)。
            if ended:
                nxt = 1
            else:
                nxt = cur + max(0, int(got_pages or 0))
            aggstore.set_kv("jv_p%d" % plate_id, nxt)
        except Exception:
            pass
        return items

    def _rand_job(path):
        """随机池/短视频单次调用(worker 线程); 失败静默(与旧行为一致)。"""
        aggnet._set_deadline_ts(_dl0)
        try:
            j = _jv_api(path, {})
            return [
                it
                for it in (_jv_lovely_item(v, seen) for v in (j.get("videoList") or []))
                if it
            ]
        except Exception:
            return []

    from concurrent.futures import ThreadPoolExecutor

    tasks = [("part", p, l) for p, _pn, l in _JV_LABELS]
    # 辅助: 随机池(新帖) + 短视频(深爬各 2 次, 非深各 1 次)
    tasks += [("rand", "sp/getDayLovelyList", 0)] * (2 if deep else 1)
    tasks += [("rand", "sp/getShortVideoData", 0)] * (2 if deep else 1)
    part_results = {}
    rand_results = []
    with ThreadPoolExecutor(max_workers=min(6, len(tasks))) as ex:
        futs = {}
        for t in tasks:
            if t[0] == "part":
                futs[ex.submit(_part_job, t[1], t[2])] = (t[1], t[2])
            else:
                futs[ex.submit(_rand_job, t[1])] = None
        for f, key in futs.items():
            try:
                r = f.result()
            except Exception:
                r = []
            if key is None:
                rand_results.extend(r)
            else:
                part_results[key] = r
    for _p, _pn, l in _JV_LABELS:
        out.extend(part_results.get((_p, l), []))
    for it in rand_results:
        out.append(it)
    if not out:
        # API 全失败: WebView 兜底(首页卡片, 浏览器内核过反爬)
        # 【双桥】列表抓取性质 → 慢桥 crawl 池(不占播放快桥)
        try:
            html = aggnet.webview_fetch(
                "https://jvlook.com/", 12000, _JVLIST_JS, pool="crawl"
            )
            for it in parse_jvlook_list(html):
                it["site"] = "jvlook"
                it["cover"] = _clean_cover(it.get("cover") or "")
                out.append(it)
        except Exception:
            pass
    return out


def _jv_abs(base, path):
    """m3u8 相对路径补全(无 Referer 探测用): / 开头拼 scheme+host, 否则拼目录。
    带 query 时去除(分片探测不需要签名参数)。"""
    try:
        from urllib.parse import urlsplit, urljoin

        p = (path or "").split("?")[0].strip()
        if not p:
            return ""
        if p.startswith("http"):
            return p
        if p.startswith("/"):
            sp = urlsplit(base)
            return "%s://%s%s" % (sp.scheme, sp.netloc, p)
        return urljoin(base, p)
    except Exception:
        return ""


# 校验结果进程内缓存: 预热/播放/缓存命中/selfHeal 多路径复用同一 URL,
# 每次全量 2-3 跳请求白耗(曾致预热 4 URL × 3 跳串行, 慢环境 30s+);
# 正缓存 120s(mp4 一次性签名分钟级失效, 过期自然重校验)/负缓存 60s(防抖动重复轰炸)。
# 2026-08-15 T4: 值升级为 [ok, kind, expire_ts] — kind 供 play_jvlook 归因
# (区分"源站已删 404 / CDN 拒出口 403 / 出口不可达超时", 用户反馈"有的能播有的不能"):
# jvlook 是聚合站, 直链来自多个 CDN 源(twimg 1233 / s3 316 / st2dc 212 /
# hhuus 150 / 4wxxd), 各源对当前出口可用性天然不同 — 归因必须点名是哪类失败。
_JV_URL_CACHE = {}  # url -> [ok, kind, expire_ts]
_JV_URL_TTL_OK = 120
_JV_URL_TTL_BAD = 60
# 域名级冷却(2026-08-15 T4): 某 CDN 源对当前出口整体不可达时, 每 URL 校验
# 要白耗超时(实测 twimg 直连超时 12s/URL, 库中 64% 直链是 twimg) —
# 同域名连续失败 >=3 次 → 冷却 60s(期间直接快速失败零网络, 播放转镜像候选);
# 换 VPN 出口后 60s 内自动解除。成功清零。只对网络/HTTP 类失败计数。
_JV_DOM_COOLDOWN = {}  # dom -> [fail_count, until_ts]
_JV_DOM_COOLDOWN_TTL = 60
# 已知源站已删 CDN 域(2026-08-15 A1 实测): st2dc.ybxzk33o1.top — VPN 出口
# 域根与任意文件路径全 404 空 body(文件+域整体删除), 直连 403 是 CF 挑战页
# (穿透后同为 404)。名单内 URL 零网络直接快速失败(省每帖 0.2-4s 白耗),
# 归因"源站已删除"而非误导"换出口"。
_JV_DEAD_DOMAINS = ("st2dc.ybxzk33o1.top",)


def _jv_dom_key(u):
    try:
        return re.sub(r"^https?://([^/:]+).*", r"\1", u)
    except Exception:
        return u


def _jv_url_ok(u, light=False):
    """兼容入口: 只返回布尔(parse_play 缓存命中/前端预热用)。"""
    return _jv_url_ok_diag(u, light)[0]


def _jv_url_ok_diag(u, light=False):
    """返回 (ok, kind): kind ∈ ok / master_net / master_http{code} /
    sub_net / sub_http{code} / seg_ok / seg_net / seg_http{code} /
    mp4_ok / mp4_net / mp4_http{code} / cooldown / no_url / exc。
    jvlook 直链可用性校验(无 Referer — twimg 带 Referer 403, 与 PlayerActivity 同规则):
    mp4: Range 0-0 探测(200/206 过);
    m3u8: GET 200+#EXTM3U 后**按列表类型抽样**:
      - 含 #EXT-X-STREAM-INF(多码率 master) → 子流 → 首分片 Range 0-0;
      - 否则 = 完整 VOD 列表(2026-08-15 实测实锤: jvlook 直链 61KB 直接列分片,
        无子流; 旧逻辑把首分片 .ts 当"子流"GET 拿到 TS 二进制判无 #EXTM3U ->
        误判死链, 播放全挂) → 首分片 Range 0-0 即可。
    P4b 语义保留: 分片 403/404 = 视频已被源站删除(半死链), 抽样挡住;
    失败返回 (False, kind)(调用方换候选/走兜底/按 kind 归因)。
    light=True(缓存命中路径)只做 master 级 1 跳(半死链由 selfHeal/播放器兜底,
    命中场景不该每次 3 跳)。
    无手动重试/无 sleep: 网络抖动由 http_get retries=0 + 负缓存 60s + 域名冷却兜底,
    死链快速失败(曾 23-43s/URL 拖垮播放)。"""
    if not u:
        return False, "no_url"
    now = time.time()
    dom = _jv_dom_key(u)
    # 已知死域(源站整体删除, 2026-08-15 A1): 零网络快速失败 + 归因 404
    # 【2026-08-25 P2 修复】死域匹配加 endswith(防子域 i0.st2dc.ybxzk33o1.top 漏判)
    if any(dom == d or dom.endswith("." + d) for d in _JV_DEAD_DOMAINS):
        return False, ("master_http404" if ".m3u8" in u else "mp4_http404")
    ck = u + ("|L" if light else "|F")  # 缓存键含 light 标记(血泪: light/full 结果
    # 深度不同 — light 只验 master 即返回 ok, full 验三级; 共用键会让半死链
    # 被 light 的 ok 掩护漏判 / full 的 false 误杀 light 场景)
    hit = _JV_URL_CACHE.get(ck)
    if hit and hit[2] > now:
        return hit[0], hit[1]
    c = _JV_DOM_COOLDOWN.get(dom)
    if c and c[1] > now:
        return False, "cooldown"
    ok, kind = _jv_url_ok_inner(u, light)
    ttl = _JV_URL_TTL_OK if ok else _JV_URL_TTL_BAD
    _JV_URL_CACHE[ck] = [ok, kind, now + ttl]
    if ok:
        _JV_DOM_COOLDOWN.pop(dom, None)
    else:
        # 2026-08-15 A1: 冷却只对**超时类**(master/sub/seg/mp4_net, 每 URL 白耗
        # 4-16s)计数 — http 状态类(403/404/其他)是确定性快速失败(0.2-4s),
        # 不需要冷却; 曾因 4wxxd 域一个 mp4 真 403 连坐同域 m3u8 活链,
        # 冷却期 60s 内 twimg 帖的 4wxxd 镜像候选全被 cooldown 秒杀(可救变不可救)
        if kind.endswith("_net") or kind == "exc":
            c = _JV_DOM_COOLDOWN.get(dom) or [0, 0]
            c[0] += 1
            if c[0] >= 3:
                c[1] = now + _JV_DOM_COOLDOWN_TTL
                c[0] = 0
            _JV_DOM_COOLDOWN[dom] = c
    if len(_JV_URL_CACHE) > 2000:
        exp = now
        for k in [k for k, v in _JV_URL_CACHE.items() if v[2] < exp]:
            _JV_URL_CACHE.pop(k, None)
    return ok, kind


def _jv_cf_challenge(data):
    """2026-08-15 A1: 403 响应体是否为 Cloudflare 人机挑战页('Just a moment...'/
    'cf-chl-widget') — st2dc 等 CDN 对 urllib 直连返回挑战页, 穿透后才是真实状态
    (实测 st2dc 穿透 = 404 源站已删); 归因必须与真 403(拒出口)区分, 文案不同。"""
    try:
        if not data:
            return False
        head = data[:600]
        return (
            b"Just a moment" in head
            or b"cf-chl-widget" in head
            or b"cf-challenge" in head
        )
    except Exception:
        return False


def _jv_url_ok_inner(u, light):
    try:
        if ".m3u8" in u:
            # 2026-08-15 G6 提速: master 抓取改 **Range 头部优先** — 完整 VOD 列表
            # (s3.jehih2z.xyz 37KB 直接列分片)分型判断(#EXT-X-STREAM-INF)与首分片
            # 行都在文件头部(实测 #EXTM3U + 版本头 + 首分片 6160.ts 在 4KB 内) —
            # 旧实现全量下载 37KB 仅做分型+取首分片(实测 1.4-1.9s/请求, 慢出口
            # 窗口 2-3s); Range 0-8191 头部一请求同时完成分型+分片提取(实测
            # 0.5-0.9s), 无 STREAM-INF 时省掉整份列表传输。多码率 master 通常
            # <8KB(子流行紧跟 STREAM-INF 标签), 8KB 覆盖足够; 若头部未见
            # STREAM-INF 且取到 8192 完整头部仍无分片行(极端文件头)才回退全量。
            data, code, _ = aggnet.http_get(
                u,
                headers={"Range": "bytes=0-8191"},
                timeout=6,
                retries=0,
                throttle=False,
            )
            if code != 200 and code != 206:
                if code == 403 and _jv_cf_challenge(data):
                    return False, "master_cf"
                return False, ("master_net" if code == 0 else "master_http%d" % code)
            if not data or b"#EXTM3U" not in data[:300]:
                return False, ("master_net" if code == 0 else "master_http%d" % code)
            txt = data.decode("utf-8", "ignore")
            # 多码率 master: 子流行可能越过 8KB 头部(多码率/长注释行) — 206
            # 截断响应无法确认完整性, 一律回退全量(子流 URL 必须完整列表内取);
            # 完整 VOD 列表(无 STREAM-INF)8KB 头部已含首分片行(实测 4KB 内),
            # 直接用头部, 免整份 37KB 列表传输
            if code == 206 and "#EXT-X-STREAM-INF" in txt:
                data, code, _ = aggnet.http_get(u, timeout=6, retries=0, throttle=False)
                if code != 200 or not data or b"#EXTM3U" not in data[:300]:
                    return False, (
                        "master_net" if code == 0 else "master_http%d" % code
                    )
                txt = data.decode("utf-8", "ignore")
            is_master = "#EXT-X-STREAM-INF" in txt
            # 完整 VOD 列表 8KB 头未见任何分片行(极端: 大量 #EXT 注释行堆在
            # 头部, 如 DATERANGE/自定义标签数百行) — Range 截断不完整, 回退
            # 全量(首分片必须在完整列表内取; 实测 jvlook 列表头 4KB 内即有分片,
            # 回退为防御性兜底, 正常路径零额外请求)
            if not is_master and code == 206:
                if not any(
                    ln.strip() and not ln.strip().startswith("#")
                    for ln in txt.splitlines()
                ):
                    data, code, _ = aggnet.http_get(
                        u, timeout=6, retries=0, throttle=False
                    )
                    if code != 200 or not data or b"#EXTM3U" not in data[:300]:
                        return False, (
                            "master_net" if code == 0 else "master_http%d" % code
                        )
                    txt = data.decode("utf-8", "ignore")
                    is_master = "#EXT-X-STREAM-INF" in txt
            if light:
                return True, "ok"
            base = u.rsplit("/", 1)[0] + "/"
            if is_master:
                # 多码率 master: 子流 → 首分片(两级抽样, 挡半死链)
                for line in txt.splitlines():
                    line = line.strip()
                    if line and not line.startswith("#"):
                        sub = _jv_abs(base, line)
                        if not sub:
                            return False, "sub_abs"
                        d2, c2, _ = aggnet.http_get(
                            sub, timeout=5, retries=0, throttle=False
                        )
                        if c2 != 200 or not d2 or b"#EXTM3U" not in d2[:300]:
                            return False, ("sub_net" if c2 == 0 else "sub_http%d" % c2)
                        # 【2026-08-23 修复】子播放列表的分片相对路径必须以 **sub 的
                        # URL 目录**为 base 二次解析(旧用 master 目录 base — 子流与
                        # master 不同目录时分片 URL 全错); 探测对象也应是首分片 seg
                        # 而非 master 自身(旧探 u = 探了个寂寞, 半死链照样放行)
                        sub_base = sub.rsplit("/", 1)[0] + "/"
                        for line2 in d2.decode("utf-8", "ignore").splitlines():
                            line2 = line2.strip()
                            if line2 and not line2.startswith("#"):
                                seg = _jv_abs(sub_base, line2)
                                if not seg:
                                    return False, "seg_abs"
                                d3, c3, _ = aggnet.http_get(
                                    seg,
                                    headers={"Range": "bytes=0-0"},
                                    timeout=4,
                                    retries=0,
                                    throttle=False,
                                    max_bytes=2048,
                                )
                                if c3 in (200, 206):
                                    return True, "seg_ok"
                                return False, (
                                    "seg_net" if c3 == 0 else "seg_http%d" % c3
                                )
                        return False, "sub_noseg"
                return True, "ok"  # master 无子流行(罕见形态): 200 即过
            # 完整 VOD 列表(分片直接列出): 首分片 Range 0-0 即证可播
            for line in txt.splitlines():
                line = line.strip()
                if line and not line.startswith("#"):
                    seg = _jv_abs(base, line)
                    if not seg:
                        return False, "seg_abs"
                    d3, c3, _ = aggnet.http_get(
                        seg,
                        headers={"Range": "bytes=0-0"},
                        timeout=4,
                        retries=0,
                        throttle=False,
                    )
                    if c3 in (200, 206):
                        return True, "seg_ok"
                    return False, ("seg_net" if c3 == 0 else "seg_http%d" % c3)
            return True, "ok"  # 无分片行: 200 即过
        data, code, _ = aggnet.http_get(
            u,
            headers={"Range": "bytes=0-0"},
            timeout=4,
            retries=0,
            throttle=False,
            max_bytes=2048,
        )
        if code in (200, 206):
            return True, "mp4_ok"
        if code == 403 and _jv_cf_challenge(data):
            return False, "mp4_cf"
        return False, ("mp4_net" if code == 0 else "mp4_http%d" % code)
    except Exception:
        return False, "exc"


def _jv_dom_has_ok(dom):
    """2026-08-15 A1: 该 CDN 域是否整体可达(进程内同域存在过成功校验记录) —
    403 归因细分用: 域可达 + 文件 403 = 源站删该文件(换出口无用);
    域不可达(零成功记录) = 拒出口(换出口可救)。"""
    for u, v in list(_JV_URL_CACHE.items()):
        if v[0] and _jv_dom_key(u) == dom:
            return True
    return False


def _jv_fail_msg(kinds, urls=()):
    """播放失败归因文案(2026-08-15 T4): jvlook 聚合多源 CDN, 按失败种类点名 —
    区分"源站已删(无解) / CDN 拒出口 403(换出口可救) / 出口不可达(开 VPN 可救)"。
    用户反馈"有的能播有的不能播" = 聚合站多源对当前出口可用性不同, 归因必须说清是哪类。
    2026-08-15 A1: 新增 CF 挑战类(master_cf/mp4_cf — 直连被 Cloudflare 人机挑战页
    拦下, 穿透后才是真实状态; st2dc 实测穿透=404 源站已删) — 归因"源站已删除"
    而非误导"换出口"(换出口同样 404)。"""
    if not kinds:
        return "该视频无可用播放地址"
    k = set(kinds)
    if k & {"master_http404", "sub_http404", "seg_http404", "mp4_http404"}:
        return "视频源站已删除(404): 该视频文件源站已移除, 无法播放"
    if k & {"master_cf", "mp4_cf"}:
        return "视频源站已删除或拦截(CDN 人机验证): 源站文件可能已移除, 无法播放"
    if any("403" in x for x in k):
        # 2026-08-15 A1: 403 细分 — ①与 net(超时)并存 = 主源(twimg)出口问题,
        # 镜像(4wxxd)文件死 → 换出口仍可能救(真机 VPN 下 twimg 常可达);
        # ②纯 403 且 403 域整体可达(同域存在成功校验记录) = 文件级死链
        # (源站删除该视频镜像, 换出口无用); ③纯 403 且域整体不可达 = 拒出口。
        if k & {"master_net", "sub_net", "seg_net", "mp4_net", "exc", "cooldown"}:
            return "视频 CDN 拒绝当前网络出口(403)且主源不可达: 请开启或更换 VPN 出口后重试; 若更换后仍失败, 则该视频源站文件可能已删除"
        dead_files = any(_jv_dom_has_ok(_jv_dom_key(u)) for u in urls)
        if dead_files:
            return (
                "视频源站文件已删除或失效(403): 该视频在所有可用源上均不存在, 无法播放"
            )
        return "视频 CDN 拒绝当前网络出口(403): 请更换 VPN 出口后重试; 若更换后仍失败, 则该视频源站文件可能已删除"
    if k & {"master_net", "sub_net", "seg_net", "mp4_net", "exc", "cooldown"}:
        return "视频 CDN 当前网络不可达: 请开启或更换 VPN 出口后重试"
    codes = sorted(set(x.split("_http")[1] for x in k if "_http" in x))
    if codes:
        return "视频源站异常(%s): 可尝试在源站打开" % "/".join(codes)
    return "视频源站已删除或不可达: 可尝试在源站打开"


def play_jvlook(page_url):
    """播放: ①本地直链(入库 images.videos, videoUrlOne 直链 m3u8/mp4)
    ②getVideoDetail API 补({plateId, videoId}, 2026-08-13 实测必需双参;
      twimg 帖 API 常给 4wxxd 活镜像 videoUrlTwo/Three — 本地直链死源时的主救路径)
    ③WebView @CLICK@ 兜底(原链路, 用封面 19 位 twimg id 匹配卡片)。
    直链校验: twimg mp4 签名一次性(分钟级失效) — mp4 必须校验可用才返回, 失效换候选。
    2026-08-15 T4: ①失败归因分类(见 _jv_fail_msg); ②域名冷却(同域连续失败
    快速跳过); ③WebView 兜底条件化 — 本地直链存在且 API 分支已执行(无论成败)
    时跳过(兜底信息源 = 同一视频条目, 只回同一批 URL, 白耗 3-93s);
    ④ext 提取 Two/Three(镜像候选一并校验)。"""
    m = re.search(r"/video/([^/?#]+)", page_url or "")
    if not m:
        # (2026-08-23 兼容) 存量库旧格式 URL: https://jvlook.com/detail?vid={id}&pId={plate}
        # — 正则只认 /video/ 时这些行全部"无可用播放地址"(id 提取失败连 API 都不调)
        m = re.search(r"[?&]vid=(\d+)", page_url or "")
    detail_id = m.group(1) if m else ""
    mq = re.search(r"[?&]pId=(\d+)", page_url or "")
    plate_id = mq.group(1) if mq else ""
    # 已校验失败的 URL 集合(本地直链/API 候选), 兜底结果与失败集相同则不再白校验
    failed = set()
    kinds = set()  # 全部失败 kind(归因用)
    local_had = False  # 本地直链是否已穷尽尝试
    api_done = False  # API 分支是否正常执行完(无论成败)
    # ①本地直链(入库 images.videos)
    if detail_id:
        try:
            import aggstore

            vid = aggstore.find_by_url("jvlook", page_url or "")
            if vid:
                v = aggstore.get_video(vid)
                cands = (v.get("videos") or []) if v else []
                if cands:
                    local_had = True
                for u in cands:
                    ok, kind = _jv_url_ok_diag(u)
                    if ok:
                        return {
                            "direct_url": u,
                            "play_type": "m3u8" if ".m3u8" in u else "mp4",
                            "cover": v.get("cover") or "",
                            "error": "",
                        }
                    failed.add(u)
                    kinds.add(kind)
                if v and v.get("url"):
                    p = re.search(r"[?&]pId=(\d+)", str(v.get("url")) or "")
                    if p and not plate_id:
                        plate_id = p.group(1)
        except Exception:
            pass
    # ②getVideoDetail({plateId, videoId}): 需要双参, 缺 pId 时尝试从库中补
    if detail_id:
        try:
            params = {"videoId": detail_id}
            if plate_id:
                params["plateId"] = plate_id
            j = _jv_api("sp/getVideoDetail", params)
            api_done = True
            vd = j.get("videoDetail") or {}
            for k in ("videoUrlOne", "videoUrlTwo", "videoUrlThree"):
                u = (vd.get(k) or "").strip()
                if u.startswith("http") and u not in failed:
                    ok, kind = _jv_url_ok_diag(u)
                    if ok:
                        return {
                            "direct_url": u,
                            "play_type": "m3u8" if ".m3u8" in u else "mp4",
                            "cover": vd.get("videoCover") or "",
                            "error": "",
                        }
                    if u.startswith("http"):
                        failed.add(u)
                        kinds.add(kind)
        except Exception:
            pass
    # WebView @CLICK@ 兜底: 仅当"本地无直链"或"API 分支未正常执行"(异常)时才有价值 —
    # 本地直链存在且 API 已跑完时, 兜底只会返回同一批已失败的 URL(failed 排除), 白耗 3-93s
    if not (local_had and api_done):
        click_id = detail_id
        if detail_id:
            try:
                import aggstore

                vid = aggstore.find_by_url("jvlook", page_url or "")
                if vid:
                    cov = aggstore.get_video(vid).get("cover") or ""
                    m19 = re.search(r"amplify_video_thumb/(\d{19})", cov)
                    if m19:
                        click_id = m19.group(1)
            except Exception:
                pass
        click = (
            "(function(){var v='"
            + (click_id or "")
            + "';var ms=document.querySelectorAll('div.movie');"
            + "localStorage.removeItem('videoMsg');"
            + "var target=null;for(var i=0;i<ms.length;i++){var im=ms[i].querySelector('img');"
            + "if(v&&im&&(im.src||'').indexOf(v)>=0){target=im;break;}}"
            + "if(!target)return 'nomatch';"
            + "['mousedown','mouseup','click'].forEach(function(t){"
            + "target.dispatchEvent(new MouseEvent(t,{bubbles:true,cancelable:true,view:window}));});"
            + "return 'ok';})()"
        )
        ext = (
            "(function(){var m={};try{m=JSON.parse(localStorage.videoMsg||'{}');}catch(e){}"
            + "return JSON.stringify({u:m.videoUrlOne||'',u2:m.videoUrlTwo||'',u3:m.videoUrlThree||'',"
            + "t:m.videoTitle||'',d:m.videoDes||'',"
            + "tags:m.videoTag||'',dur:m.duration||'',cover:m.videoCover||''});})()"
        )
        res = aggnet.webview_fetch(
            "https://jvlook.com/", 3000, "@CLICK@" + click + "@EXTRACT@" + ext
        )
        if isinstance(res, str):
            try:
                res = json.loads(res)
            except Exception:
                res = None
        if res:
            for uu in ("u", "u2", "u3"):
                u = (res.get(uu) or "") if isinstance(res, dict) else ""
                if u and u not in failed:
                    ok, kind = _jv_url_ok_diag(u)
                    if ok:
                        return {
                            "direct_url": u,
                            "play_type": "m3u8" if ".m3u8" in u else "mp4",
                            "cover": res.get("cover") or "",
                            "error": "",
                        }
                    failed.add(u)
                    kinds.add(kind)
    # 兜底仅 1 次(2026-08-15: 本地直链+API 已覆盖 99% 场景, 兜底是极小概率
    # 事件; 原二次重试在无桥/桥忙环境双倍白等 wait+90s 缓冲, 删除)
    # 【2026-11-26】失效标记: 所有候选都判定为"源文件已删"(分片/文件 403/404,
    # 如 Twitter 原推被删)时返回 dead=True, 由 parse_play 落库并从默认列表隐藏;
    # 网络类失败(kind 以 _net/cooldown/cf 开头)不打标 — 换出口还有救。
    _dead_kinds = {
        # 只认"分片/文件级 403/404": 此时 master 已 200(证明主机可达), 是单条
        # 源文件被删; master 级 403 可能是整站出口封锁, 打标会误伤全站, 排除。
        "seg_http403",
        "seg_http404",
        "mp4_http403",
        "mp4_http404",
    }
    _dead_flag = bool(kinds) and all(k in _dead_kinds for k in kinds)
    return {
        "direct_url": "",
        "play_type": "",
        # 已判定源文件删除时用明确文案(不再误导"换出口"), 与 dead 打标一致
        "error": (
            "视频源站文件已删除(分片 403/404): 该视频已自动标记失效, 刷新列表后不再显示"
            if _dead_flag
            else _jv_fail_msg(kinds, failed)
        ),
        "dead": _dead_flag,
    }


def _crawl_jvlook_loop(stop_after_empty=3, max_pages=0, limit=30):
    """中文大全持续爬: 分区目录(getLabelVideoList)每轮 5 分区 × 2 页
    (2026-08-14 主源, 全站 ~37 万条, 游标 kv jv_p{plateId} 由 _jv_fetch_list
    内部自管递进) + 随机池/短视频保新;
    随机池无页码概念(每次 20 条随机抽样)。【P3-1】crawlc_jvlook_0 轮次 kv
    读写删除(无实义 — start 参数已删), 仅留本地轮次计数供进度显示/max_pages。"""
    import time as _t
    import aggnet
    import aggstore

    step = 0
    empty_streak = 0
    while not aggnet._CRAWL_STOP.is_set():
        aggnet._prog2(cur_section="随机推荐", cur_page=step + 1, round=1)
        items = _jv_fetch_list(limit)
        if items:
            try:
                n = aggstore.upsert_videos(items)
            except Exception:
                n = 0
            aggnet._prog2(fetched=len(items), added=n, scanned=1)
            empty_streak = 0 if n else empty_streak + 1
        else:
            empty_streak += 1
        step += 1
        if empty_streak >= stop_after_empty:
            aggnet._prog2(hint="中文大全连续 %d 轮无新增, 本轮暂停" % stop_after_empty)
            break
        if max_pages and step > max_pages:
            break
        _t.sleep(1)
    aggnet._prog2(
        running=False,
        hint="已停止" if aggnet._CRAWL_STOP.is_set() else "完成",
    )


_C.SITES["jvlook"] = {
    "name": "中文大全",
    # 2026-08-13 纯 Python API 破解(sign+AES, 直链直接返回): fetch_list 走 _jv_fetch_list,
    # 主源 = getDayLovelyList 随机池(网站自身"猜你喜欢"内容, 与网页 plate1-4 同源)反复
    # 调用累积 + getShortVideoData(短视频); 移除动态流(微密圈博主, 与网站无关);
    # pages 仅作站点分区展示(getTabList 实测分区: 4=短视频/5=长视频/6=AV/7=动漫)
    "pages": [
        {"url": "https://jvlook.com/", "tag": "最新推荐"},
        {"url": "https://jvlook.com/plate1", "tag": "短视频"},
        {"url": "https://jvlook.com/plate2", "tag": "长视频"},
        {"url": "https://jvlook.com/plate3", "tag": "AV"},
        {"url": "https://jvlook.com/plate4", "tag": "动漫"},
    ],
    "parse": parse_jvlook_list,
    "play": play_jvlook,
}


def jv_cover_backfill(limit=40):
    """存量空封面回填(2026-08-29 用户"明明有图加视频却不显示封面"):
    st2dc 图床已恢复, 但旧数据入库时 cover 被置空(旧置空逻辑) — 逐条
    getVideoDetail 补 videoCover。每轮 limit 条(防请求风暴), 游标 kv
    jv_coverbf 记录进度, 抓完一轮返回 {"done","left","fixed"}。
    由 refresh 收尾/调度调用, 渐进清零。"""
    import re as _re
    import aggstore as _as
    fixed = done = 0
    last_id = int(_as.get_kv("jv_coverbf_id", "0") or 0)
    try:
        while done < int(limit or 40):
            with _as._LOCK:
                c = _as._db()
                rows = c.execute(
                    "SELECT id, page_url FROM videos "
                    "WHERE site='jvlook' AND deleted=0 AND (cover IS NULL OR cover='') "
                    "AND id > ? ORDER BY id LIMIT 40",
                    (last_id,),
                ).fetchall()
            if not rows:
                _as.set_kv("jv_coverbf_id", "0")  # 一轮扫完, 下轮从头查漏
                return {"ok": True, "done": done, "fixed": fixed, "left": 0}
            for vid, purl in rows:
                last_id = vid
                done += 1
                m = _re.search(r"/video/(\d+)", purl or "")
                mp = _re.search(r"[?&]pId=(\d+)", purl or "")
                if not m:
                    continue
                try:
                    params = {"videoId": m.group(1)}
                    if mp:
                        params["plateId"] = mp.group(1)
                    j = _jv_api("sp/getVideoDetail", params)
                    cov = ((j.get("videoDetail") or {}).get("videoCover") or "").strip()
                    if cov:
                        with _as._LOCK:
                            c2 = _as._db()
                            c2.execute("UPDATE videos SET cover=? WHERE id=?", (cov, vid))
                            c2.commit()
                        fixed += 1
                except Exception:
                    continue
                if done >= int(limit or 40):
                    break
        _as.set_kv("jv_coverbf_id", str(last_id))
    except Exception:
        pass
    return {"ok": True, "done": done, "fixed": fixed}
