# -*- coding: utf-8 -*-
"""抖音采集器：curl_cffi 直连搜索接口（跳过 a_bogus 签名）。

为什么不用 a_bogus 签名：
    抖音网页搜索接口 `/aweme/v1/web/general/search/single/` 本身不校验 a_bogus
    （MediaCrawler 的 client.py 对含 "/v1/web/general/search" 的 URI 一律跳过签名），
    而是靠「完整浏览器 Cookie + msToken + x-tt-argus + uifid + 固定浏览器指纹参数 +
    与浏览器一致的 TLS 指纹」识别。实测用 f2 给该接口签 a_bogus 反而触发 verify_check，
    而 curl_cffi（chrome131 指纹）直连能稳定拿到真实数据。
"""
import random
import time
import urllib.parse
from datetime import datetime, timezone, timedelta

from .. import config
from ..auth import mark_expired
from ..base import BaseScraper
from ..config import get_cred

# 与 curl_cffi 的 chrome131 TLS 指纹匹配的 UA（实测用 Chrome/120 会与指纹不一致）
_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


def _web_id():
    """生成 19 位 webid（抖音 web 端设备标识，每次请求随机即可）。"""
    return str(random.randint(10 ** 18, 10 ** 19 - 1))


class DouyinScraper(BaseScraper):
    platform = "douyin"
    METHODS = [
        {"id": "direct", "name": "直连搜索接口", "tier": 1},
        {"id": "mediacrawler", "name": "MediaCrawler", "tier": 4},
    ]
    MC_PLATFORM = "dy"

    def _cred(self, credentials):
        cookie = get_cred(credentials, "douyin_cookie")
        ms_token = get_cred(credentials, "douyin_ms_token")
        if not cookie:
            raise RuntimeError(
                "抖音需要登录 Cookie（含 HttpOnly sessionid）与 msToken，请通过 "
                "Credentials(douyin_cookie=..., douyin_ms_token=...) 或环境变量 "
                "MULTICRAWL_DOUYIN_COOKIE / MULTICRAWL_DOUYIN_MSTOKEN 提供")
        return cookie, ms_token or ""

    def _search_direct(self, keyword, count=20, credentials=None, **kwargs):
        try:
            from curl_cffi import requests
        except ImportError as e:  # noqa: BLE001
            raise RuntimeError("抖音需要 curl_cffi：pip install curl_cffi") from e

        cookie, ms_token = self._cred(credentials)
        ckd = {}
        for part in cookie.split(";"):
            part = part.strip()
            if "=" in part:
                k, v = part.split("=", 1)
                ckd[k.strip()] = v.strip()
        uifid = ckd.get("UIFID") or ckd.get("UIFID_TEMP", "")
        referer = ("https://www.douyin.com/search/%s"
                   "?aid=f594bbd9-a0e2-4651-9319-ebe3cb6298c1&type=general"
                   % urllib.parse.quote(keyword))

        def _params(offset, search_id):
            return {
                # 业务参数
                "search_channel": "aweme_general", "enable_history": "1",
                "keyword": keyword, "search_source": "tab_search",
                "query_correct_type": "1", "is_filter_search": "0",
                "from_group_id": "7378810571505847586", "offset": str(offset),
                "count": "15", "need_filter_settings": "1",
                "list_type": "multi", "search_id": search_id,
                # 固定浏览器指纹（与真实抖音 web 端一致）
                "device_platform": "webapp", "aid": "6383", "channel": "channel_pc_web",
                "version_code": "190600", "version_name": "19.6.0",
                "update_version_code": "170400", "pc_client_type": "1",
                "cookie_enabled": "true", "browser_language": "zh-CN",
                "browser_platform": "MacIntel", "browser_name": "Chrome",
                "browser_version": "125.0.0.0", "browser_online": "true",
                "engine_name": "Blink", "os_name": "Mac OS", "os_version": "10.15.7",
                "cpu_core_num": "8", "device_memory": "8", "engine_version": "109.0",
                "platform": "PC", "screen_width": "2560", "screen_height": "1440",
                "effective_type": "4g", "round_trip_time": "50",
                "webid": _web_id(), "msToken": ms_token,
            }

        def _headers():
            return {
                "User-Agent": _UA, "Cookie": cookie, "Host": "www.douyin.com",
                "Origin": "https://www.douyin.com/",
                "Referer": urllib.parse.quote(referer, safe=":/"),
                "Content-Type": "application/json;charset=UTF-8",
                "x-tt-argus": "1", "uifid": uifid,
            }

        records, seen = [], set()
        offset, search_id, retry = 0, "", 0
        while len(records) < count:
            r = requests.get(
                "https://www.douyin.com/aweme/v1/web/general/search/single/",
                params=_params(offset, search_id), headers=_headers(),
                impersonate="chrome131", timeout=30)
            if r.status_code in (401, 403):
                # 401 = 登录态被拒；403 = 风控拦截（非登录失效），不清凭证
                if r.status_code == 401:
                    mark_expired("douyin", f"接口返回 HTTP {r.status_code}")
                    raise RuntimeError(
                        "抖音登录态已过期，已清除凭证，请重新扫码登录（UI 面板点「扫码登录」）")
                raise RuntimeError(
                    "抖音接口返回 HTTP 403（风控拦截，非登录态失效），登录态已保留。请稍后重试")
            j = r.json()
            code = j.get("status_code")
            data = j.get("data")
            logid = (j.get("extra") or {}).get("logid") or r.headers.get("x-tt-logid") or ""
            if not data:
                nil_type = (j.get("search_nil_info") or {}).get("search_nil_type") or ""
                if nil_type in ("verify_check", "verify_center", "verify_code"):
                    config.log(f"[douyin] 搜索被风控拦截 nil_type={nil_type} logid={logid}")
                    raise RuntimeError(
                        "抖音搜索触发风控（%s），登录态已保留。请稍后重试或重新扫码登录" % nil_type)
                # 无 nil_type 的空 data 通常是接口限流（status_code=0、data=[]），
                # 冷却约 20s 会恢复，不能误判为登录失效。
                if retry == 0:
                    retry += 1
                    config.log(f"[douyin] offset={offset} 空数据（status_code={code}，"
                               f"可能是限流），20s 后重试")
                    time.sleep(20)
                    continue
                # 重试后仍空：首页判失效，翻页判「结果到头」正常结束
                if offset == 0:
                    reason = f"搜索返回空数据（status_code={code}，cookie 可能失效）"
                    mark_expired("douyin", reason)
                    raise RuntimeError(
                        "抖音登录态已过期，已清除凭证，请重新扫码登录（UI 面板点「扫码登录」）")
                config.log(f"[douyin] offset={offset} 持续空数据，视为结果到头")
                break
            retry = 0
            if code != 0:
                config.log(f"[douyin] status_code={code} 但 data 非空，按部分结果处理")
            for item in data:
                rec = self._parse(item)
                if rec and rec.get("url") and rec["url"] not in seen:
                    seen.add(rec["url"])
                    records.append(rec)
                    if len(records) >= count:
                        break
            if len(records) >= count:
                break
            # 翻页：offset 步长 10，search_id 必须带上一页的 logid（否则翻页返回空）
            offset += 10
            search_id = logid
            time.sleep(5)
        return records[:count]

    def _parse(self, item):
        aweme = item.get("aweme_info") or {}
        if not aweme:
            mix = item.get("aweme_mix_info") or {}
            mix_items = mix.get("mix_items") or []
            aweme = mix_items[0] if mix_items else {}
        if not aweme:
            return None
        st = aweme.get("statistics") or {}
        author = aweme.get("author") or {}
        aid = aweme.get("aweme_id") or aweme.get("aweme_id_str")
        ts = aweme.get("create_time") or 0
        pub = datetime.fromtimestamp(ts, tz=timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S") if ts else ""
        return {
            "platform": "douyin",
            "title": (aweme.get("desc") or "").strip(),
            "author": author.get("nickname", ""),
            "publish_time": pub,
            "duration_sec": int((aweme.get("duration") or 0) // 1000),
            # 抖音搜索接口不返回真实播放量（statistics.play_count 恒为 0，详情接口才有），填 None 与 weibo/xhs 一致
            "play_count": st.get("play_count") or None,
            "like_count": st.get("digg_count") or 0,
            "comment_count": st.get("comment_count") or 0,
            "share_count": st.get("share_count") or 0,
            "coin_count": None,
            "favorite_count": st.get("collect_count") or 0,
            "danmaku_count": None,
            "url": f"https://www.douyin.com/video/{aid}" if aid else "",
            "data_source": "real",
        }
