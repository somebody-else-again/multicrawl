# -*- coding: utf-8 -*-
"""抖音采集器：f2 本地签名（a_bogus）+ httpx 直连。"""
import time
import urllib.parse
from datetime import datetime, timezone, timedelta

from .. import config
from ..auth import mark_expired
from ..base import BaseScraper
from ..config import get_cred


class DouyinScraper(BaseScraper):
    platform = "douyin"
    METHODS = [
        {"id": "f2", "name": "f2本地签名", "tier": 2},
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

    def _search_f2(self, keyword, count=20, credentials=None, **kwargs):
        try:
            import httpx
            from f2.apps.douyin.utils import ABogusManager
        except ImportError as e:  # noqa: BLE001
            raise RuntimeError("抖音需要 f2 + httpx：pip install f2 httpx") from e

        cookie, ms_token = self._cred(credentials)
        records, seen = [], set()
        offset = 0
        while len(records) < count:
            params = {
                "aid": "6383", "device_platform": "webapp", "version_code": "180800",
                "keyword": keyword, "search_channel": "aweme_general",
                "offset": str(offset), "count": "10",
                "search_source": "normal_search", "query_correct_type": "1",
            }
            url = ABogusManager.model_2_endpoint(
                config.UA,
                "https://www.douyin.com/aweme/v1/web/general/search/single/",
                params, "search")
            try:
                r = httpx.get(url, headers={
                    "User-Agent": config.UA,
                    "Referer": "https://www.douyin.com/search/" + urllib.parse.quote(keyword),
                    "Cookie": cookie, "msToken": ms_token,
                }, timeout=30)
                if r.status_code in (401, 403):
                    if offset == 0:
                        mark_expired("douyin", f"接口返回 HTTP {r.status_code}")
                        raise RuntimeError(
                            "抖音登录态已过期，已清除凭证，请重新扫码登录（UI 面板点「扫码登录」）")
                    break
                j = r.json()
            except RuntimeError:
                raise
            except Exception as e:  # noqa: BLE001
                config.log(f"[douyin] offset={offset} 失败: {e}")
                break
            if j.get("status_code") != 0:
                code = j.get("status_code")
                config.log(f"[douyin] status_code={code} msg={j.get('status_msg')}")
                if offset == 0:
                    mark_expired("douyin", f"接口返回 status_code={code}（{j.get('status_msg') or 'cookie 可能失效'}）")
                    raise RuntimeError(
                        "抖音登录态已过期，已清除凭证，请重新扫码登录（UI 面板点「扫码登录」）")
                break
            data = j.get("data") or []
            if not data:
                # 正常搜索至少返回若干条；首页即空分两种：
                # ① verify_check 等风控 → 账号被风控，登录态其实有效，不清凭证，
                #    提示用户在网页端完成人机验证（与小红书「没有权限」同性质）；
                # ② 无 nil_type → 更可能是登录态失效，清凭证。
                if offset == 0:
                    nil_type = (j.get("search_nil_info") or {}).get("search_nil_type") or ""
                    if nil_type in ("verify_check", "verify_center", "verify_code"):
                        raise RuntimeError(
                            "抖音账号触发风控（%s），登录态已保留。请打开 www.douyin.com "
                            "搜索页完成人机验证后重试" % nil_type)
                    reason = (f"搜索返回空数据（{nil_type}）" if nil_type
                              else "搜索返回空数据（cookie 可能失效）")
                    mark_expired("douyin", reason)
                    raise RuntimeError(
                        "抖音登录态已过期或触发风控，已清除凭证，请重新扫码登录（UI 面板点「扫码登录」）")
                break
            for item in data:
                rec = self._parse(item)
                if rec and rec.get("url") and rec["url"] not in seen:
                    seen.add(rec["url"])
                    records.append(rec)
                    if len(records) >= count:
                        break
            offset += 10
            time.sleep(1.2)
        return records[:count]

    def _parse(self, item):
        aweme = item.get("aweme_info") or {}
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
            "play_count": st.get("play_count") or 0,
            "like_count": st.get("digg_count") or 0,
            "comment_count": st.get("comment_count") or 0,
            "share_count": st.get("share_count") or 0,
            "coin_count": None,
            "favorite_count": st.get("collect_count") or 0,
            "danmaku_count": None,
            "url": f"https://www.douyin.com/video/{aid}" if aid else "",
            "data_source": "real",
        }
