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

    def _parse_duration(self, s):
        """解析 'MM:SS' 或 'HH:MM:SS' 时长字符串为秒。"""
        if not s or not isinstance(s, str):
            return 0
        parts = s.split(":")
        try:
            parts = [int(p) for p in parts]
        except ValueError:
            return 0
        if len(parts) == 2:
            return parts[0] * 60 + parts[1]
        if len(parts) == 3:
            return parts[0] * 3600 + parts[1] * 60 + parts[2]
        return 0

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
                seen.add(bvid)
                records.append(self._from_meta(bvid, title, v))
                if len(records) >= count:
                    break
            page += 1
            time.sleep(0.4)
        return records[:count]

    def _from_meta(self, bvid, title, v):
        """直接用搜索接口的 meta 填表（零额外请求）；author 缺失时补一次 view。"""
        author = (v.get("author") or v.get("uname") or "").strip()
        if not author:
            # 搜索 meta 偶尔不含作者，单条补一次 view 请求
            url = f"https://api.bilibili.com/x/web-interface/view?bvid={bvid}"
            try:
                j = self._fetch_json(url, retries=1)
                if j.get("code") == 0:
                    d = j.get("data") or {}
                    author = ((d.get("owner") or {}).get("name") or "").strip()
            except Exception:
                pass
        pub = v.get("pubdate") or 0
        ts = datetime.fromtimestamp(pub, tz=CST).strftime("%Y-%m-%d %H:%M:%S") if pub else ""
        return {
            "platform": "bilibili",
            "title": title,
            "author": author,
            "publish_time": ts,
            "duration_sec": self._parse_duration(v.get("duration")),
            "play_count": v.get("play", 0),
            "like_count": v.get("like", 0),
            "comment_count": v.get("review", 0),
            "share_count": None,  # 搜索 meta 无分享数，需详情接口
            "coin_count": None,  # 需详情接口，meta 不提供
            "favorite_count": v.get("favorites", 0),
            "danmaku_count": v.get("danmaku", 0),
            "url": f"https://www.bilibili.com/video/{bvid}",
            "data_source": "real",
        }
