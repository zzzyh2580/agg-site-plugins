# -*- coding: utf-8 -*-
# M2 拆分: 站 [tg] 专属代码。由 tools 生成; conf 于文件底部注册进 _common.SITES。

from . import _common as _C

# ---------------- 站点配置表(列表 URL) ----------------
def _tg_local_thumb(cid, mid):
    """TG 条目本地缩略图封面(只读 thumbs 缓存目录, 绝不发网络);
    未缓存/异常返回空串(静默, 不阻塞列表构建, 缩略图由前端/播放路径异步补齐)。
    2026-08-16 D 修复: 直查文件系统(THUMBS_DIR/{cid}_{mid}.jpg), 不再调
    media_thumb — 后者取 tg_core._LOCK(非重入), 而本函数可能在持锁路径中被
    调用(media_download/_sync_tg_to_agg 下载后入库) → 同线程重入/跨线程等锁
    死锁。文件检查与 media_thumb(local_only=1) 行为完全一致(存在且非空即返回)。"""
    try:
        import os as _os

        from tg_media import THUMBS_DIR

        p = _os.path.join(
            THUMBS_DIR, "%s_%s.jpg" % (str(cid).strip(), str(mid).strip())
        )
        if _os.path.exists(p) and _os.path.getsize(p) > 0:
            return "file://" + p
    except Exception:
        pass
    return ""
def _parse_tg_list(limit=0):
    """TG 虚拟站列表: 从本地 TG 媒体目录构建条目(已下载内容即时入站)。
    limit=0 表示全量扫描(本地目录, 毫秒级, 保证全部媒体入库)。"""
    import os

    items = []
    try:
        import tg_core

        d = tg_core.MEDIA_DIR
        if not os.path.isdir(d):
            return items
        files = sorted(os.listdir(d), reverse=True)
        if limit and limit > 0:
            files = files[:limit]
        for f in files:
            name, ext = os.path.splitext(f)
            ext = ext.lower()
            typ = {
                ".jpg": "photo",
                ".mp4": "video",
                ".gif": "gif",
                ".ogg": "voice",
            }.get(ext)
            if typ is None:
                continue
            parts = name.rsplit("_", 1)
            if len(parts) != 2:
                continue
            cid, mid = parts
            path = os.path.join(d, f)
            try:
                fsz = os.path.getsize(path)
                if fsz <= 0:
                    continue
            except OSError:
                continue
            # P2-5 第二道防线: photo 大图(>8MB)不建封面直链(前端直连全量
            # data URL 有内存风险, _img_fetch 3MB 上限 PIL 降采样兜底) —
            # 条目保留, 详情经 img() 降采样可看
            big_photo = typ == "photo" and fsz > 8 * 1024 * 1024
            is_video = typ in (
                "video",
                "voice",
            )  # gif 不再是视频: ExoPlayer 无 GIF extractor,
            # 播放必失败(P2-2) — type 保持 "image", 详情页走图片查看器, 不显示播放按钮
            # 封面: photo 用原图直链(小图); 视频/动图/语音用本地缩略图
            # (media_thumb local_only 读缓存, 未缓存留空 — 视频卡片不再全灰)
            cover = ("file://" + path) if typ == "photo" and not big_photo else ""
            if not cover and typ in ("video", "gif", "voice"):
                cover = _tg_local_thumb(cid, mid)
            entry = {
                "site": "tg",
                "title": "TG %s#%s" % (cid, mid),
                "views": 0,
                "duration": "",
                "cover": cover,
                "page_url": "tg:%s:%s" % (cid, mid),
                "type": "video" if is_video else "image",
                "tags": "",
                "images": (
                    # 【P2-3】videos 与全项目约定一致存纯 URL 字符串数组(原 {url,name}
                    # dict 使 _tk_filter_alive 探测异常 → TG 视频被误判死整体踢出
                    # TK 刷片池; 前端选集/aggstore 归一化也只认字符串)。
                    # name 冗余删除: 文件名由路径即可推出。
                    {"videos": ["file://" + path]}
                    if is_video
                    else {"imgs": ["file://" + path]}
                ),
                "desc": "",
                "section": "已下载媒体",  # 与 SITES pages tag 一致, 站点页分区 chips 不再空(P3-1)
            }
            items.append(entry)
    except Exception:
        pass
    return items
def _play_tg(page_url):
    """TG 虚拟站播放: 本地文件直链(聚合站播放器直接播 file://)。"""
    import os

    try:
        if not page_url or not str(page_url).startswith("tg:"):
            return {"direct_url": "", "play_type": "", "error": "无效条目"}
        parts = str(page_url).split(":", 2)
        if len(parts) != 3:
            return {"direct_url": "", "play_type": "", "error": "无效条目"}
        cid, mid = parts[1], parts[2]
        import tg_core

        for ext, ptype in (
            (".mp4", "mp4"),
            (
                ".ogg",
                "ogg",
            ),  # P3-1: 语音流正确类型(曾硬编码 mp3, 播放器按扩展名设 mimeType)
        ):
            p = os.path.join(tg_core.MEDIA_DIR, "%s_%s%s" % (cid, mid, ext))
            if os.path.exists(p):
                return {"direct_url": "file://" + p, "play_type": ptype, "error": ""}
        # 【P3-11】GIF 不再伪装 mp4(ExoPlayer 无 GIF extractor 必失败黑屏) —
        # 明确报错引导走图片查看(__piShow)
        if os.path.exists(os.path.join(tg_core.MEDIA_DIR, "%s_%s.gif" % (cid, mid))):
            return {
                "direct_url": "",
                "play_type": "",
                "error": "GIF 请用图片查看",
            }
        return {"direct_url": "", "play_type": "", "error": "本地文件不存在"}
    except Exception as e:
        return {"direct_url": "", "play_type": "", "error": str(e)}

_C.SITES['tg'] = (
{
        "name": "TG 群聊",
        # 虚拟站(2026-08-15): 列表/播放全部来自手机本地 TG 媒体目录(files/tg/media),
        # 由 TG 管理大师收割/下载产生; 加入站点导航后与其他站一致展示/播放。
        "pages": [{"url": "tg://list", "tag": "已下载媒体"}],
        "parse": _parse_tg_list,
        "play": _play_tg,
    }
)

