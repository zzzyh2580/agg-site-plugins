# -*- coding: utf-8 -*-
# 站 [huangguoai] 专属代码（2026-11-27 破解接入）。
#
# 站点: 黄果短剧 huangguoai.com（成人 AI 短剧，免费+广告，无付费墙）
# 协议（真机 Chrome 实测）:
#   - 列表: GET /api/videos?page=N&page_size=20 → 20/页, total≈1953, 98 页, 明文 JSON
#   - 详情: GET /api/videos/{id} → episodes[{ep_num,status,title,duration}], 明文 JSON
#   - 播放: 必须走 dx150 edge 加密通道（POST /api/playback/request）:
#       hello: {v:1,type:"hello",client_pub:b64url(P-256 未压缩公钥)}
#         → {kid,sid,site,server_pub,salt,server_time,expires_at}
#       ECDH P-256 → HKDF-SHA256(salt, info="dx150-edge-v1\n{scope}\n{site}\n{kid}\n{sid}\nreq|res")
#       call: {v:1,type:"call",kid,sid,seq,ts,ciphertext:b64url(AES-256-GCM)}
#         IV 12B 末 4B=seq 大端; AAD="info\ndir\nseq\nts"; 明文
#         {"request":{method,path,body:b64(实际body),content_type,...}}
#       内层响应 {status,headers,body:b64(实际响应)}; session TTL≤600s, seq 从 1
#   - 播放地址: POST /api/videos/{id}/playback（第1集）
#              POST /api/videos/{id}/episodes/{ep}/playback（第N集）
#     → data.streams.main = m3u8（URL 自带 auth_key, 实测无 x-cdn-auth 头也 200/206）
#   - 封面 pic.qnlycc.cn 带 auth_key, 匿名可直取
# 规则: 仅接免费内容；不触碰 154.92.54.134 的 VIP/金币付费站。

import base64
import hashlib
import hmac
import json
import re
import struct
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin

import aggnet

from ._common import _clean_cover, _clean_desc_text, _dur_sec_to_str

_HG_BASE = "https://huangguoai.com"
_HG_BASE_CACHE = {"ts": 0.0, "val": ""}
_HG_EDGE_SCOPE = "playback"
_HG_CACHE_TTL = 1500.0  # 25min（m3u8 auth_key 实测有效窗约 2h；留足余量）
_HG_EP_CACHE = {}  # (base, id) -> (ts, videos, eps_ok)
_HG_CACHE_LOCK = threading.Lock()
_HG_URL_RE = re.compile(r"/video/(\d+)(?:/ep-(\d+))?", re.I)
_HG_EP_Q_RE = re.compile(r"[?&]ep=(\d+)", re.I)


def _hg_base():
    """站点基域（kv `huangguoai_base` 可覆盖，5 分钟内存缓存；换域免重编译）。"""
    now = time.time()
    c = _HG_BASE_CACHE
    if c["val"] and now - c["ts"] < 300:
        return c["val"]
    b = _HG_BASE
    try:
        import aggstore

        v = (aggstore.get_kv("huangguoai_base", "") or "").strip()
        if v.startswith("http"):
            b = v.rstrip("/")
    except Exception:
        pass
    c["val"] = b
    c["ts"] = now
    return b


def _hg_parse_url(page_url):
    """从详情/选集页 URL 提取 (id, ep)；无法识别返回 (0, 1)。"""
    m = _HG_URL_RE.search(page_url or "")
    if m:
        return int(m.group(1)), int(m.group(2) or 1)
    m2 = _HG_EP_Q_RE.search(page_url or "")
    m3 = re.search(r"/video/(\d+)", page_url or "")
    if m3:
        return int(m3.group(1)), int(m2.group(1)) if m2 else 1
    return 0, 1


def _hg_get_json(path, timeout=15):
    base = _hg_base()
    data, code, _ = aggnet.http_get(
        base + path,
        referer=base + "/",
        headers={
            "Accept": "application/json",
            "User-Agent": aggnet.UA_MOBILE,
        },
        timeout=timeout,
        retries=1,
        desktop=False,
    )
    if code != 200 or not data:
        return None
    try:
        return json.loads(data.decode("utf-8", "ignore"))
    except Exception:
        return None


def _hg_post_json(path, payload, timeout=15):
    base = _hg_base()
    data, code, _ = aggnet.http_post(
        base + path,
        payload,
        headers={"Accept": "application/json", "Referer": base + "/"},
        timeout=timeout,
        retries=1,
        desktop=False,
    )
    if not data:
        return None, code
    try:
        return json.loads(data.decode("utf-8", "ignore")), code
    except Exception:
        return None, code


def _b64u(data):
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _b64u_dec(text):
    s = str(text or "")
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _hkdf_sha256(ikm, salt, info, n=32):
    prk = hmac.new(salt, ikm, hashlib.sha256).digest()
    t = b""
    okm = b""
    i = 1
    while len(okm) < n:
        t = hmac.new(prk, t + info + bytes([i]), hashlib.sha256).digest()
        okm += t
        i += 1
    return okm[:n]


class _HgEdge(object):
    """一个 dx150 edge 会话（playback scope）。非线程安全；每个线程独立实例。"""

    def __init__(self, scope=_HG_EDGE_SCOPE):
        self.scope = scope
        self.lock = threading.RLock()
        self.kid = ""
        self.sid = ""
        self.info = ""
        self.key_req = ""
        self.key_res = ""
        self.seq = 0
        self.off = 0
        self.expires = 0.0

    def _alive(self):
        return bool(self.key_req and self.key_res) and time.time() < self.expires and self.seq < 16000

    def open(self):
        with self.lock:
            self._open()

    def _open(self):
        priv_b64, pub_b64 = aggnet._edge_keypair()
        hello, code = _hg_post_json(
            "/api/%s/request" % self.scope,
            {"v": 1, "type": "hello", "client_pub": _b64u(base64.b64decode(pub_b64))},
            timeout=15,
        )
        if not hello or hello.get("type") != "hello":
            raise RuntimeError("edge hello failed (HTTP %s)" % (code or "?"))
        kid = str(hello.get("kid") or "")
        sid = str(hello.get("sid") or "")
        site = str(hello.get("site") or "huangguoai.com")
        spub = str(hello.get("server_pub") or "")
        salt = _b64u_dec(hello.get("salt") or "")
        if not (kid and sid and spub and salt):
            raise RuntimeError("edge hello fields missing")
        peer_b64 = base64.b64encode(_b64u_dec(spub)).decode()
        shared = base64.b64decode(aggnet._edge_ecdh(priv_b64, peer_b64))
        info = "dx150-edge-v1\n%s\n%s\n%s\n%s" % (self.scope, site, kid, sid)
        self.kid = kid
        self.sid = sid
        self.info = info
        self.key_req = base64.b64encode(
            _hkdf_sha256(shared, salt, (info + "\nreq").encode("utf-8"))
        ).decode()
        self.key_res = base64.b64encode(
            _hkdf_sha256(shared, salt, (info + "\nres").encode("utf-8"))
        ).decode()
        try:
            st = int(hello.get("server_time") or 0)
            ex = int(hello.get("expires_at") or 0)
        except Exception:
            st, ex = 0, 0
        now = int(time.time())
        self.off = (st - now) if st else 0
        ttl = max(0, min(600, ex - st)) if (st and ex) else 300
        self.expires = time.time() + max(30, ttl - 10)
        self.seq = 0

    def call(self, method, path, body_obj=None):
        """加密调用；返回 (内层 HTTP status, 内层 body bytes)。"""
        body_bytes = json.dumps(
            body_obj if body_obj is not None else {},
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
        last_err = None
        for attempt in range(2):
            with self.lock:
                if not self._alive():
                    try:
                        self._open()
                    except Exception as e:
                        raise RuntimeError("edge session: %s" % e)
                self.seq += 1
                seq = self.seq
                ts = int(time.time()) + self.off
                iv = b"\x00" * 8 + struct.pack(">I", seq & 0xFFFFFFFF)
                iv_b64 = base64.b64encode(iv).decode()
                aad_req = "%s\nreq\n%d\n%d" % (self.info, seq, ts)
                inner = {
                    "request": {
                        "method": method,
                        "path": path,
                        "body": base64.b64encode(body_bytes).decode(),
                        "content_type": "application/json",
                        "channel_code": "",
                    }
                }
                plain = json.dumps(inner, separators=(",", ":"), ensure_ascii=False).encode(
                    "utf-8"
                )
                ct = aggnet._edge_gcm_encrypt(self.key_req, iv_b64, aad_req, plain)
                packet = {
                    "v": 1,
                    "type": "call",
                    "kid": self.kid,
                    "sid": self.sid,
                    "seq": seq,
                    "ts": ts,
                    "ciphertext": _b64u(ct),
                }
                resp, code = _hg_post_json(
                    "/api/%s/request" % self.scope, packet, timeout=15
                )
                if resp is None:
                    last_err = "HTTP %s" % (code or "timeout")
                    self.key_req = ""
                    self.key_res = ""
                    self.expires = 0
                    if attempt == 0:
                        continue
                    raise RuntimeError("edge call " + last_err)
                err = resp.get("error")
                if err:
                    last_err = str(err)
                    self.key_req = ""
                    self.key_res = ""
                    self.expires = 0
                    if "session_expired" in last_err and attempt == 0:
                        continue
                    raise RuntimeError("edge error: " + last_err)
                ctext = resp.get("ciphertext")
                if resp.get("type") != "result" or not ctext:
                    last_err = "bad packet"
                    self.key_req = ""
                    self.key_res = ""
                    self.expires = 0
                    if attempt == 0:
                        continue
                    raise RuntimeError("edge bad response")
                aad_res = "%s\nres\n%d\n%d" % (self.info, seq, ts)
                pt = aggnet._edge_gcm_decrypt(
                    self.key_res, iv_b64, aad_res, _b64u_dec(ctext)
                )
                try:
                    j = json.loads(pt.decode("utf-8", "ignore"))
                except Exception as e:
                    raise RuntimeError("edge plaintext: %s" % e)
                try:
                    status = int(j.get("status") or 0)
                except Exception:
                    status = 0
                try:
                    body = base64.b64decode(j.get("body") or "")
                except Exception:
                    body = b""
                return status, body
        raise RuntimeError("edge call failed: " + str(last_err))


def _hg_detail(vid):
    j = _hg_get_json("/api/videos/%s" % vid)
    if isinstance(j, dict) and (j.get("status") == 1 or j.get("data")):
        d = j.get("data")
        if isinstance(d, dict):
            return d
    return {}


def _hg_eps_meta(detail):
    """详情 episodes[] -> 可播集号（status!=0），无数据时退回 [1]。"""
    eps = []
    for e in (detail or {}).get("episodes") or []:
        if not isinstance(e, dict):
            continue
        try:
            n = int(e.get("ep_num") or 0)
            st = int(e.get("status") if e.get("status") is not None else 1)
        except Exception:
            continue
        if n > 0 and st != 0:
            eps.append(n)
    return sorted(set(eps)) or [1]


def _hg_playback(session, vid, ep):
    """取单集 m3u8；失败返回 ''。"""
    ep = int(ep or 1)
    if ep <= 1:
        path = "/api/videos/%s/playback" % vid
    else:
        path = "/api/videos/%s/episodes/%s/playback" % (vid, ep)
    try:
        status, body = session.call("POST", path, {})
    except Exception:
        return ""
    if status != 200 or not body:
        return ""
    try:
        j = json.loads(body.decode("utf-8", "ignore"))
        d = j.get("data") or {}
        u = ((d.get("streams") or {}).get("main") or "").strip()
        if u and not u.startswith("http"):
            u = urljoin(_hg_base() + "/", u)
        return u
    except Exception:
        return ""


def _hg_fetch_all(vid, detail=None, max_eps=0, prefer=0):
    """取该剧集直链（4 会话并行 + 失败集单会话补漏），返回 (videos, eps_ok)。
    videos 与 eps_ok 顺序对齐；完整结果缓存 25min。
    max_eps>0 时只取前 N 集(首播提速, 不写完整缓存); prefer 集不在窗口内则替换末位。"""
    base = _hg_base()
    key = (base, int(vid))
    now = time.time()
    with _HG_CACHE_LOCK:
        c = _HG_EP_CACHE.get(key)
        if c and now - c[0] < _HG_CACHE_TTL:
            return c[1], c[2]
    if detail is None:
        detail = _hg_detail(vid)
    eps_all = _hg_eps_meta(detail)
    partial = bool(max_eps and len(eps_all) > max_eps)
    if partial:
        eps = list(eps_all[:max_eps])
        try:
            prefer = int(prefer or 0)
        except Exception:
            prefer = 0
        if prefer and prefer in eps_all and prefer not in eps:
            eps = eps[:-1] + [prefer]
            eps = sorted(set(eps))
    else:
        eps = list(eps_all)
    got = {}

    def _worker(chunk):
        out = {}
        try:
            s = _HgEdge()
            s.open()
            for ep in chunk:
                u = _hg_playback(s, vid, ep)
                if u:
                    out[ep] = u
        except Exception:
            pass
        return out

    n = 4 if len(eps) >= 8 else (2 if len(eps) >= 3 else 1)
    chunks = [eps[i::n] for i in range(n)]
    if chunks:
        try:
            with ThreadPoolExecutor(max_workers=len(chunks)) as ex:
                for part in ex.map(_worker, chunks):
                    if part:
                        got.update(part)
        except Exception:
            pass
    missing = [ep for ep in eps if ep not in got]
    if missing:
        try:
            s = _HgEdge()
            s.open()
            for ep in missing:
                u = _hg_playback(s, vid, ep)
                if u:
                    got[ep] = u
        except Exception:
            pass
    videos = [got[ep] for ep in eps_all if ep in got]
    eps_ok = [ep for ep in eps_all if ep in got]
    if videos and not partial:
        with _HG_CACHE_LOCK:
            _HG_EP_CACHE[key] = (time.time(), videos, eps_ok)
            if len(_HG_EP_CACHE) > 512:
                _HG_EP_CACHE.clear()
    return videos, eps_ok


def parse_huangguoai_list(text):
    """列表 JSON -> items（字段映射已按真机实测：duration 秒字符串 / tags 数组）。"""
    try:
        j = json.loads(text or "")
    except Exception:
        return []
    data = (j or {}).get("data") or {}
    rows = data.get("items") or []
    out = []
    base = _hg_base()
    for it in rows:
        if not isinstance(it, dict):
            continue
        vid = it.get("id")
        title = (it.get("title") or "").strip()
        if not vid or not title:
            continue
        tags = it.get("tags") or []
        if isinstance(tags, list):
            tags = [str(x).strip() for x in tags if str(x).strip()]
        elif isinstance(tags, str):
            tags = [x.strip() for x in re.split(r"[,，]", tags) if x.strip()]
        else:
            tags = []
        try:
            epc = int(it.get("episode_count") or it.get("total_episodes") or 0)
        except Exception:
            epc = 0
        if epc > 1 and "短剧" not in tags:
            tags.append("短剧")
        desc = _clean_desc_text(it.get("description") or "")
        try:
            views = int(it.get("hot") or it.get("collect_count") or 0)
        except Exception:
            views = 0
        out.append(
            {
                "title": title,
                "page_url": base + "/video/%s/" % vid,
                "cover": _clean_cover(it.get("cover") or ""),
                "duration": _dur_sec_to_str(it.get("duration")),
                "views": views,
                "desc": desc[:2000],
                "tags": ",".join(tags[:8]),
                "vcount": epc,
                "type": "album" if epc > 1 else "video",
            }
        )
    return out


def play_huangguoai(page_url):
    """详情页 URL -> 直链 + 全集合集（is_multi_ep=1 供播放器播完连播）。"""
    vid, selected = _hg_parse_url(page_url)
    if not vid:
        return {"direct_url": "", "play_type": "", "error": "黄果短剧: 无法识别视频 ID"}
    try:
        detail = _hg_detail(vid)
        eps_all = _hg_eps_meta(detail)
        # 首播只取前 6 集(约 2-4s 起播); 详情页 enrich 会在后台补齐全部并缓存,
        # 之后点选集/再次解析即命中完整缓存。prefer 保证直链选集页不串集。
        videos, eps_ok = _hg_fetch_all(
            vid, detail=detail, max_eps=6, prefer=selected
        )
        if not videos:
            return {
                "direct_url": "",
                "play_type": "",
                "error": "黄果短剧: 播放地址获取失败（edge API 无响应）",
            }
        idx = 0
        try:
            if selected in eps_ok:
                idx = eps_ok.index(selected)
        except Exception:
            idx = 0
        if idx >= len(videos):
            idx = 0
        return {
            "direct_url": videos[idx],
            "play_type": "m3u8",
            "videos": videos,
            "is_multi_ep": 1 if len(eps_all) > 1 else 0,
            "error": "",
        }
    except Exception as e:
        return {"direct_url": "", "play_type": "", "error": "黄果短剧: %s" % e}


def enrich_huangguoai(page_url):
    """详情页懒抓：一次性取全集合集直链并回写 images.videos（详情页选集网格/连播）。"""
    vid, _ = _hg_parse_url(page_url)
    if not vid:
        return {"ok": False}
    try:
        videos, _eps = _hg_fetch_all(vid)
        if not videos:
            return {"ok": False}
        import aggstore

        rid = aggstore.find_by_url("huangguoai", page_url)
        if rid is None:
            return {"ok": False}
        old = aggstore.get_video(rid) or {}
        if (old.get("videos") or []) == videos:
            return {"ok": True, "changed": False}
        fields = {
            "vcount": len(videos),
            "images": {
                "videos": videos,
                "imgs": old.get("images") or [],
                "videocovers": old.get("videocovers") or [],
            },
        }
        if len(videos) > 1:
            fields["type"] = "album"
        aggstore.update_video(rid, **fields)
        return {"ok": True, "changed": True, "videos": len(videos)}
    except Exception:
        return {"ok": False}


# 注册进聚合站注册表（M2 拆分约定：conf 在文件底部注册）
from . import _common as _C  # noqa: E402

_C.SITES["huangguoai"] = {
    "name": "黄果短剧",
    # 2026-11-27 破解：明文列表/详情 + edge 加密播放（详见文件头注释）
    "pages": [
        {"url": _hg_base() + "/api/videos?page={p}", "tag": "AI短剧"},
    ],
    "parse": parse_huangguoai_list,
    "play": play_huangguoai,
    "headers": {
        "Accept": "application/json",
        "User-Agent": aggnet.UA_MOBILE,
        "Referer": _hg_base() + "/",
    },
    "timeout": 15,
}
