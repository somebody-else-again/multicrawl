# -*- coding: utf-8 -*-
"""知乎采集器：Cookie + search_v3 接口，无签名。"""
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone, timedelta

from .. import config
from ..auth import mark_expired
from ..base import BaseScraper
from ..config import get_cred

EM_RE = re.compile(r"</?em[^>]*>")
CST = timezone(timedelta(hours=8))


class ZhihuScraper(BaseScraper):
    platform = "zhihu"
    METHODS = [
        {"id": "api", "name": "Cookie+搜索接口", "tier": 1},
        {"id": "mediacrawler", "name": "MediaCrawler", "tier": 4},
    ]
    MC_PLATFORM = "zhihu"

    def _cookie(self, credentials):
        c = get_cred(credentials, "zhihu_cookie")
        if not c:
            raise RuntimeError(
                "知乎需要登录 Cookie（z_c0 / d_c0 / _xsrf），请通过 "
                "Credentials(zhihu_cookie=...) 或环境变量 MULTICRAWL_ZHIHU_COOKIE 提供")
        return c

    def _search_api(self, keyword, count=20, credentials=None, **kwargs):
        cookie = self._cookie(credentials)
        records, seen = [], set()
        offset = 0
        while len(records) < count:
            q = urllib.parse.quote(keyword)
            url = (f"https://www.zhihu.com/api/v4/search_v3"
                   f"?t=general&q={q}&correction=1&offset={offset}&limit=20")
            try:
                j = self._fetch(url, cookie)
            except urllib.error.HTTPError as e:
                if e.code in (401, 403):
                    config.log(f"[zhihu] offset={offset} HTTP {e.code}，登录态失效")
                    mark_expired("zhihu", f"搜索接口返回 HTTP {e.code}")
                    raise RuntimeError(
                        "知乎登录态已过期，已清除凭证，请重新扫码登录（UI 面板点「扫码登录」）") from e
                config.log(f"[zhihu] offset={offset} 失败: {e}")
                break
            except Exception as e:  # noqa: BLE001
                config.log(f"[zhihu] offset={offset} 失败: {e}")
                break
            data = j.get("data") or []
            if not data:
                if offset == 0:
                    mark_expired("zhihu", "搜索接口返回空数据（登录态可能失效）")
                    raise RuntimeError(
                        "知乎登录态可能失效（接口返回空数据），已清除凭证，请重新扫码登录（UI 面板点「扫码登录」）")
                break
            for d in data:
                if d.get("type") == "search_result":
                    rec = self._parse(d.get("object") or {})
                    if rec and rec.get("url") and rec["url"] not in seen:
                        seen.add(rec["url"])
                        records.append(rec)
                        if len(records) >= count:
                            break
            offset += 20
            if (j.get("paging") or {}).get("is_end"):
                break
            time.sleep(1.0)
        return records[:count]

    def _fetch(self, url, cookie):
        req = urllib.request.Request(url, headers={
            "User-Agent": config.UA, "Referer": "https://www.zhihu.com/", "Cookie": cookie})
        with urllib.request.urlopen(req, timeout=25) as r:
            return json.loads(r.read().decode("utf-8"))

    def _parse(self, obj):
        t = obj.get("type")
        if t not in ("answer", "article", "video", "zvideo", "question"):
            return None
        q = obj.get("question") or {}
        title = EM_RE.sub("", obj.get("title") or q.get("name") or "").strip()
        if not title:
            return None
        oid = obj.get("id")
        if t == "answer":
            qid = q.get("id")
            url = (f"https://www.zhihu.com/question/{qid}/answer/{oid}"
                   if qid else (obj.get("url") or ""))
        elif t == "article":
            url = f"https://zhuanlan.zhihu.com/p/{oid}"
        elif t in ("video", "zvideo"):
            url = f"https://www.zhihu.com/zvideo/{oid}"
        else:
            url = f"https://www.zhihu.com/question/{oid}"
        url = (url or "").replace("https://api.zhihu.com", "https://www.zhihu.com")
        ts = obj.get("created_time") or 0
        pub = datetime.fromtimestamp(ts, tz=CST).strftime("%Y-%m-%d %H:%M:%S") if ts else ""
        return {
            "platform": "zhihu",
            "title": title,
            "author": (obj.get("author") or {}).get("name") or "匿名用户",
            "publish_time": pub,
            "duration_sec": 0,
            "play_count": obj.get("visits_count") or 0,
            "like_count": obj.get("voteup_count") or 0,
            "comment_count": obj.get("comment_count") or 0,
            "share_count": None,
            "coin_count": None,
            "favorite_count": obj.get("favorites_count") or 0,
            "danmaku_count": None,
            "url": url,
            "data_source": "real",
        }
