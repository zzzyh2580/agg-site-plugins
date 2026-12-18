# -*- coding: utf-8 -*-
# M2 拆分: 站 [mogu] 专属代码。由 tools 生成; conf 于文件底部注册进 _common.SITES。

from . import _common as _C

import re
import aggnet

from ._common import (
    _cursor_commit,
    _cursor_next,
    _cursor_reset,
    _dur_sec_to_str,
    _fresh_urls,
    _int_views,
)

# ---------------- 蘑菇视频(mgsp, 91PORNY 镜像, 2026-08-13 纯 Python API 破解) ----------------
# 跳转链: jeannehenin.com 停放页 → mggg.js → iframe 日期域名 mgsp4.today → Vue SPA。
# API(aggnet._mg_api): DoH newh5.mgsp.me TXT 发现线路 + sign=MD5(MD5(rid+"xxxxxx5200")+"xxxxxx5200")
# + 响应 AES-CBC(key=iv=MD5("xxxxxx5200").hexdigest() ASCII 字节)。
# 列表: vod/list {page,limit,types,labels,order}(total 10000 cap, 10-30 条/页, 页码无上限);
# 详情: vod/info {id} → hls_type/line_id; 播放: playurl {vod_id,hls_type,line_id} → m3u8 直链;
# 免费/VIP 视频游客均直拿(付费墙仅前端 UI); 封面 AES 密文(文件名 UUID 为密码);
# 纯视频站: 无正文/图集(默认不爬图片)。
_MGU_TYPES = [  # (typeid, 分区名); 0 = 默认(最新) — 2026-08-14 实测: 服务端 types
    # 过滤已全部失效(带任何 typeid 返回 data.total=10000 但 list=[]), 仅作展示保留
    (0, "最新"),
    (41, "原创热点"),
    (1, "国产"),
    (2, "华人AV"),
    (3, "日韩AV"),
    (49, "网黄"),
    (4, "成人动漫"),
    (5, "欧美"),
    (6, "综艺"),
]
def parse_mogu_list(html):
    """蘑菇视频纯 API 站: 列表不走 HTML 解析(fetch_list 特例 _mogu_fetch_list 接管)"""
    return []
def _mogu_item(it, section=""):
    """蘑菇视频列表项 -> 入库 dict(cover 拼图床域名; page_url 用虚拟 URL 存 vod id)"""
    import aggnet as _anet

    vid = it.get("id")
    if not vid:
        return None
    title = (it.get("title") or "").strip()
    if not title:
        return None
    cover = it.get("cover") or ""
    if cover and not cover.startswith("http"):
        cover = _anet._mg_photo_domain() + "/" + cover.lstrip("/")
    tags = []
    for lb in it.get("labels") or []:
        n = lb.get("name") if isinstance(lb, dict) else None
        if n and n not in tags:
            tags.append(n)
    if section and section not in tags:
        tags.append(section)
    users = it.get("users") or []
    author = ""
    if users and isinstance(users[0], dict):
        author = users[0].get("name") or ""
    return {
        "site": "mogu",
        "title": title,
        "cover": cover,
        "duration": _dur_sec_to_str(it.get("duration") or 0),  # API 给整秒 -> MM:SS
        "views": _int_views(it.get("views")),  # 实测 int; 字符串("1.2万")防御
        "author": author,
        "tags": ",".join(tags) if tags else "",
        "section": section,  # 分区写 section(与内容标签分离, 站点分区筛选依赖)
        "desc": "",
        "page_url": "https://mgsp.vip/v/" + str(vid),
        "extra": "",
    }
def _mogu_fetch_list(limit=20, start=0, deep=False, pages_per=2, keep_head=True):
    """蘑菇视频列表(2026-08-14 API 改版适配, 根因实测):
    - 服务端 types 分区过滤**已全部失效**: 带任何 typeid 都返回
      data.total=10000 但 list=[]; 列表项也不再有 typeid/labels 字段
      -> 旧"分区轮换"方案每轮只抓到"最新"40 条(永远同一批, 去重后 0 新增),
      轮换分区游标 crawlc_mogu_{i} 全部卡死 1 = "爬取不动"根因。
    - 现在唯一有效维度 = **order 排序池** + **page 深翻**(实测 page 1-100 零重叠,
      页码无上限)。实测 time/views 两池内容完全相同(同一排序), 真正互斥的
      是 time(最新, id 201120 起)与默认 order(推荐池, id 199722 起)。
    - 重写: order=time(最新)/order=默认(推荐)两个池并行页码轮换:
      非 deep: keep_head=True 时 [page1(保新帖) + 深页 2+start ~ 2+start+pages_per-1],
      持续爬取 keep_head=False(深页全量, 不浪费请求在已爬的 page1);
      深爬:    每池 8 页窗口(p0=1+start*8 平移, 无界递增)。
    - section: time→"最新", 默认→"推荐"(站点页分区 chips 对应更新)。
    - 每页 limit=30(API 支持 10-30 条/页, 默认 20 浪费 1/3 请求);
    - 429 限流: state["ratelimited"]=True 并提前结束本轮(调用方退避重试,
      不计为空页); 200 成功页数记入 state["ok_pages"](供持续爬取区分"真空页"
      与"网络失败")。
    返回 (items, state): state = {"ratelimited": bool, "ok_pages": int,
    "got_pages": int(深窗实际抓到数据页数, P2-4 游标按实到页推进用)}。"""
    import aggnet as _anet

    out = []
    seen = set()
    per_page = 30  # API 上限 30 条/页(实测 2026-08-14, limit>30 会 400)
    rl = False
    ok_pages = 0
    if deep:
        p0 = 1 + (int(start) or 0) * 8
        pages = list(range(p0, p0 + 8))
    else:
        p0 = 2 + int(start or 0)
        pp = max(1, int(pages_per or 2))
        pages = ([1] if keep_head else []) + list(range(p0, p0 + pp))
    cap = max(int(limit or 20), len(pages) * 2 * per_page)
    rl = False
    stale = 0  # 【S4】时序池零新增连续计数(推荐池为洗牌位不适用)
    win_got = 0  # 【P2-4】深窗内实际抓到数据的最大页数(time/推荐两池取最深,
    # 保新页 pn==1 不计入 — 游标推进只对应深窗 range(p0, p0+pp))
    for order, sec in (("time", "最新"), ("", "推荐")):
        if rl:
            break
        stale = 0
        pool_got = 0
        for pn in pages:
            if len(out) >= cap:
                break
            if _anet._CRAWL_STOP.is_set():
                break  # 用户停止: 页间即时退出(每页 API 0.25-1s)
            try:
                j = _anet._mg_api(
                    "/api/v2/vod/list",
                    {
                        "page": pn,
                        "limit": per_page,
                        "types": "",
                        "labels": "",
                        "order": order,
                    },
                )
            except _anet._MGRateLimit:
                # 429 限流: 剩余页继续打也是 429, 跳出当前池(调用方降级保护)
                rl = True
                break
            except Exception:
                # 【P2-1】失败即止(2026-08-24): 网络异常继续翻后续页会把
                # pool_got/win_got 推高 → 游标越过本失败页永久丢失; break 后
                # 本页号 = 已推进位置+1, 下轮原位重试(三态写回语义不变)
                break
            if j is None:
                continue
            ok_pages += 1
            lst = ((j or {}).get("data") or {}).get("list") or []
            if not lst:
                break
            if pn != 1:
                pool_got += 1
            _page_new = []
            _page_all = []  # 【P3-12】整页 items(去重前), 门控判旧用
            for it in lst:
                v = _mogu_item(it, sec)
                if v:
                    _page_all.append(v)
                    if v["page_url"] not in seen:
                        seen.add(v["page_url"])
                        out.append(v)
                        _page_new.append(v)
            # 【S4 2026-08-23】时序池第 2 页起查库判新旧, 连续 2 页零新增止损 —
            # 盲抓整个窗口才发现全是旧的; 推荐池是洗牌位(首页全旧≠深页旧)不做门控。
            # 【P3-12】判定改用整页 _page_all(去重前): 旧条件 `and _page_new` 在
            # 整页全是批内重复时为空 → 止损永不触发(S4 盲区, 洗牌块重复页白抓到底)
            if order == "time" and pn > 1 and _page_all:
                if _fresh_urls("mogu", _page_all) == 0:
                    stale += 1
                    if stale >= 2:
                        break
                else:
                    stale = 0
        win_got = max(win_got, pool_got)
    return out[:cap], {"ratelimited": rl, "ok_pages": ok_pages, "got_pages": win_got}
def play_mogu(page_url):
    """蘑菇视频播放: 虚拟 URL https://mgsp.vip/v/{vod_id} → playurl → m3u8 直链。
    提速(2026-08-14 实测 5/5): 绝大多数视频 hls_type=vodhls&line_id=1,
    先默认参数直接 playurl(1 请求, 实测 0.25s), 失败才回退 vod/info 拿
    真实 hls_type/line_id 再 playurl(2 请求) — 缓存未命中时省 1 个串行往返。
    G7 提速(2026-08-15): _mg_api 传 throttle=False + quick_fail=True —
    ①播放解析跳过 0.6s 全局节流等待(实测 play_mogu 0.588s 中节流等待占大头,
      跳过后期望 ~0.1s, _MG_PACE["last"] 照常更新不破坏列表节流节奏);
    ②429 立即失败提示(不 sleep 15-90s 退避, 交 selfHeal/用户重试)。
    免费/VIP 视频游客均可拿(付费墙仅前端 UI)。
    短签名(t=+sign=): parse_play 已入短签名站名单(TTL 3300s + t= 过期戳校验)。"""
    import aggnet as _anet

    m = re.search(r"/v/(\d+)", page_url or "")
    if not m:
        return {"direct_url": "", "play_type": "", "error": "无效播放地址"}
    vid = int(m.group(1))
    try:
        j2 = _anet._mg_api(
            "/api/v2/vod/playurl",
            {"vod_id": vid, "hls_type": "vodhls", "line_id": 1},
            throttle=False,
            quick_fail=True,
        )
        u = ((j2 or {}).get("data") or {}).get("play_url") or ""
        if u:
            return {"direct_url": u, "play_type": "m3u8", "error": ""}
    except _anet._MGRateLimit:
        # 429 限流: 回退请求也大概率 429, 直接快速失败(不白打 info+playurl 双请求,
        # 限流窗口 2-5 分钟, 缓存不写; 用户重试/selfHeal 在窗口期过后自然恢复)
        return {"direct_url": "", "play_type": "", "error": "接口限流(429), 稍后重试"}
    except Exception:
        pass
    # 默认参数失败(少数视频 hls_type/line_id 不同): 回退 info+playurl 双请求
    hls_type, line_id = "vodhls", 1
    try:
        j = _anet._mg_api(
            "/api/v2/vod/info", {"id": vid}, throttle=False, quick_fail=True
        )
        d = (j or {}).get("data") or {}
        hls_type = d.get("hls_type") or "vodhls"
        line_id = d.get("line_id") or 1
    except _anet._MGRateLimit:
        return {"direct_url": "", "play_type": "", "error": "接口限流(429), 稍后重试"}
    except Exception:
        pass
    try:
        j2 = _anet._mg_api(
            "/api/v2/vod/playurl",
            {"vod_id": vid, "hls_type": hls_type, "line_id": line_id},
            throttle=False,
            quick_fail=True,
        )
        u = ((j2 or {}).get("data") or {}).get("play_url") or ""
        if u:
            return {"direct_url": u, "play_type": "m3u8", "error": ""}
        return {"direct_url": "", "play_type": "", "error": "未获取到播放地址"}
    except _anet._MGRateLimit:
        return {"direct_url": "", "play_type": "", "error": "接口限流(429), 稍后重试"}
    except Exception as e:
        return {
            "direct_url": "",
            "play_type": "",
            "error": "解析失败(%s)" % str(e or "")[:60],
        }
def _crawl_mogu_loop(stop_after_empty=3, max_pages=0, limit=20):
    """蘑菇视频持续爬(2026-08-14 中断/效率根治): order 池(time/推荐)页码无界递进,
    每轮 2 池 × 3 个深页 × 30 条/页(约 180 条, keep_head=False 不浪费请求在
    已爬过的 page1) — 修复前每轮 [page1+1 深页] 只有约 40 条新增且一半请求白费。
    游标 kv(crawlc_mogu_0) — 与 fetch_list/_deep_fetch_site 统一同键
    (原 crawlc_mogu_p 独立键互不相通, 重启/切换入口进度断裂); 页码无上限。
    中断根治(实测根因): 站方 429 限流(突发约 20+ 请求触发, 窗口 2-5 分钟),
    旧代码把限流当空页 -> 连续 3 轮空自动中断。现在:
    - 429 限流轮: 退避 40s 重试同一批(游标不推进, 不计空轮, 不中断);
    - 全网络失败轮(非 429, ok_pages=0): 短退避 8s 重试, 不计空轮;
    - 只有真·空页(200 但 list 空)连续 stop_after_empty 轮才暂停(页码爬到底);
    - 已爬过内容(upsert 0 新增)不当作空轮。"""
    import time as _t
    import aggstore

    step = _cursor_next("mogu", 0, 0)  # 游标语义: 双池页码游标(crawlc_mogu_0, 基线 0)
    empty_streak = 0
    done_hint = ""
    # 注: crawlc_mogu_0 游标键被持续爬(+3)/fetch_list(+pages_per)/deep(×8 窗口)
    # 三入口共用且步长单位不同(已知现状, 不做键位重构 — 重叠由去重吸收)
    while not aggnet._CRAWL_STOP.is_set():
        aggnet._prog2(cur_section="最新/推荐", cur_page=step + 2, round=1)
        items, mg = _mogu_fetch_list(limit, start=step, pages_per=3, keep_head=False)
        if mg["ratelimited"]:
            # 429 限流: 窗口期约 2-5 分钟, 退避后重试同一批(游标不推进)
            aggnet._prog2(hint="蘑菇视频 API 限流(429), 40s 后重试…")
            _t.sleep(40)
            continue
        if not items:
            if mg["ok_pages"] == 0:
                # 全部请求网络失败(非 429): 短退避重试, 不推进游标/不计空轮
                aggnet._prog2(hint="蘑菇视频网络异常, 8s 后重试…")
                _t.sleep(8)
                continue
            # 真·空页(200 但无内容): 页码已爬到底
            empty_streak += 1
            _t.sleep(1)  # 【2026-08-23】真空页连击加间隔(防贴脸打 API)
            if empty_streak >= stop_after_empty:
                done_hint = (
                    "蘑菇视频已爬到底(连续 %d 轮真空页), 本轮暂停" % stop_after_empty
                )
                aggnet._prog2(hint=done_hint)
                # 【2026-08-23 修复】到底回绕归 0(对齐 yznb 语义): kv 残留深处
                # 步号时下次续爬从池底空页区开始, 新帖永远爬不到
                _cursor_reset("mogu", 0, pn=0)  # 游标语义: 真空到底回绕回 0
                break
        else:
            empty_streak = 0
            try:
                n = aggstore.upsert_videos(items)
            except Exception:
                n = 0
            aggnet._prog2(fetched=len(items), added=n, scanned=1)
            # (2026-08-15 深度优化) 游标按窗口宽度推进(+3, 与 fetch_list 同键
            # 语义一致): 旧 step+1 使深页窗口重叠 2/3 页(每轮 2 请求重复,
            # 12 请求/轮 1/3 白耗) — 与 fetch_list 的 +pages_per 对齐
            step += 3
            _cursor_commit("mogu", 0, step)  # kv 持久化: 重启续爬
            if max_pages and step > max_pages:
                break
    aggnet._prog2(
        running=False,
        hint=done_hint or ("已停止" if aggnet._CRAWL_STOP.is_set() else "完成"),
    )

_C.SITES['mogu'] = (
{
        "name": "蘑菇视频",
        # 2026-08-13 纯 Python API 破解(sign + AES-CBC, 91PORNY 镜像"蘑菇鬼鬼"):
        # 覆盖域名 jeannehenin.com(停放页) → mggg.js → iframe 日期域名 mgsp4.today
        # → Vue SPA; API 线路 DoH(newh5.mgsp.me TXT)发现 + /util/ping 选可用;
        # fetch_list 走 _mogu_fetch_list(分区轮换 + 页码递增);
        # 免费/VIP 视频 playurl 游客均直拿 m3u8(付费墙仅前端 UI, 实测 6/6);
        # m3u8 带 t=+sign= 短签名(parse_play 已入短签名站名单, 每次播放重解析);
        # 封面 AES 密文(文件名 UUID 为密码, aggnet._mg_dec_cover);
        # pages 仅作站点分区展示(vod/type 父分类, fetch_list 由特例接管)
        "pages": [
            # 2026-08-14 API 改版: types 分区过滤全部失效, 数据只有 time(最新)/
            # 默认(推荐)两个排序池, 分区 chips 对齐实际 section
            {"url": "https://mgsp.vip/#/", "tag": "最新"},
            {"url": "https://mgsp.vip/#/recommend", "tag": "推荐"},
        ],
        "parse": parse_mogu_list,
        "play": play_mogu,
    }
)

