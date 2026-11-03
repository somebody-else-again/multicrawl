# -*- coding: utf-8 -*-
"""B站采集器：公开 API，无需登录 / 签名。"""
import http.cookiejar
import json
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone, timedelta

from .. import config
from ..base import BaseScraper

EM_RE = re.compile(r"</?em[^>]*>")
CST = timezone(timedelta(hours=8))


class BilibiliScraper(BaseScraper):
    platform = "bilibili"
    METHODS = [
        {"id": "api", "name": "公开API", "tier": 1},
        {"id": "mediacrawler", "name": "MediaCrawler", "tier": 4},
    ]
    MC_PLATFORM = "bili"

    def __init__(self):
        cj = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
        self.opener.addheaders = [
            ("User-Agent", config.UA),
            ("Referer", "https://www.bilibili.com/"),
        ]
        # 先访问首页拿 buvid3 cookie，避免搜索接口 412 风控
        try:
            self.opener.open("https://www.bilibili.com/", timeout=20).read()
        except Exception:
            pass

    def _fetch_json(self, url, retries=3, backoff=2.0):
        last = None
        for _ in range(retries):
            try:
                raw = self.opener.open(url, timeout=30).read()
                return json.loads(raw.decode("utf-8"))
            except Exception as e:  # noqa: BLE001
                last = e
                time.sleep(backoff)
        raise last

    def _search_api(self, keyword, count=20, **kwargs):
        records, seen = [], set()
        page = 1
        while len(records) < count and page <= 50:
            q = urllib.parse.quote(keyword)
            url = (f"https://api.bilibili.com/x/web-interface/search/type"
                   f"?search_type=video&keyword={q}&page={page}&page_size=30")
            try:
                j = self._fetch_json(url)
            except Exception as e:  # noqa: BLE001
                config.log(f"[bilibili] 搜索 {keyword} p{page} 失败: {e}")
                break
            if j.get("code") != 0:
                config.log(f"[bilibili] code={j.get('code')}，停止")
                break
            result = (j.get("data") or {}).get("result") or []
            if not result:
                break
            for v in result:
                bvid = v.get("bvid")
                title = EM_RE.sub("", v.get("title") or "").strip()
                if not bvid or not title or bvid in seen:
                    continue
                seen.add(bvid)  # 先入 seen，避免 _detail 失败后重复请求
                rec = self._detail(bvid, v)
                if rec:
                    records.append(rec)
                    if len(records) >= count:
                        break
            page += 1
            time.sleep(0.4)
        return records[:count]

    def _detail(self, bvid, meta):
        url = f"https://api.bilibili.com/x/web-interface/view?bvid={bvid}"
        try:
            j = self._fetch_json(url, retries=2)
        except Exception:
            return None
        if j.get("code") != 0:
            return None
        d = j.get("data") or {}
        st = d.get("stat") or {}
        pub = d.get("pubdate") or meta.get("pubdate") or 0
        ts = datetime.fromtimestamp(pub, tz=CST).strftime("%Y-%m-%d %H:%M:%S") if pub else ""
        return {
            "platform": "bilibili",
            "title": (d.get("title") or meta.get("title") or "").strip(),
            "author": (d.get("owner") or {}).get("name") or meta.get("author", ""),
            "publish_time": ts,
            "duration_sec": d.get("duration") or meta.get("duration") or 0,
            "play_count": st.get("view", 0),
            "like_count": st.get("like", 0),
            "comment_count": st.get("reply", 0),
            "share_count": st.get("share", 0),
            "coin_count": st.get("coin", 0),
            "favorite_count": st.get("favorite", 0),
            "danmaku_count": st.get("danmaku", 0),
            "url": f"https://www.bilibili.com/video/{bvid}",
            "data_source": "real",
        }
