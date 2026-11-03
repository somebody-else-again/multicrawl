# -*- coding: utf-8 -*-
"""抖音采集器：f2 本地签名（a_bogus）+ httpx 直连。"""
import time
import urllib.parse
from datetime import datetime, timezone, timedelta

from .. import config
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
                j = r.json()
            except Exception as e:  # noqa: BLE001
                config.log(f"[douyin] offset={offset} 失败: {e}")
                break
            if j.get("status_code") != 0:
                config.log(f"[douyin] status_code={j.get('status_code')} msg={j.get('status_msg')}")
                break
            data = j.get("data") or []
            if not data:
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
