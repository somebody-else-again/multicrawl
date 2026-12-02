# -*- coding: utf-8 -*-
"""微博采集器：Cookie + 主站接口，无签名（勿用 m.weibo.cn，会 -100）。"""
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

from .. import config
from ..auth import mark_expired
from ..base import BaseScraper
from ..config import get_cred


class LoginExpired(RuntimeError):
    """微博登录态失效（接口层识别出的确定信号）。"""


class WeiboScraper(BaseScraper):
    platform = "weibo"
    METHODS = [
        {"id": "api", "name": "Cookie+主站接口", "tier": 1},
        {"id": "mediacrawler", "name": "MediaCrawler", "tier": 4},
    ]
    MC_PLATFORM = "wb"

    def _cookie(self, credentials):
        c = get_cred(credentials, "weibo_cookie")
        if not c:
            raise RuntimeError(
                "微博需要登录 Cookie（SUB / SUBP / XSRF-TOKEN），请通过 "
                "Credentials(weibo_cookie=...) 或环境变量 MULTICRAWL_WEIBO_COOKIE 提供")
        return c

    def _search_api(self, keyword, count=20, credentials=None, **kwargs):
        cookie = self._cookie(credentials)
        records, seen = [], set()
        page = 1
        while len(records) < count and page <= 50:
            try:
                j = self._search(keyword, page, cookie)
            except LoginExpired as e:
                config.log(f"[weibo] p{page} {e}")
                mark_expired("weibo", str(e))
                raise RuntimeError(
                    "微博登录态已过期，已清除凭证，请重新扫码登录（UI 面板点「扫码登录」）") from e
            except Exception as e:  # noqa: BLE001
                config.log(f"[weibo] p{page} 失败: {e}")
                break
            sts = j.get("statuses") or []
            if not sts:
                break
            for st in sts:
                rec = self._parse(st)
                if rec and rec.get("url") and rec["url"] not in seen:
                    seen.add(rec["url"])
                    records.append(rec)
                    if len(records) >= count:
                        break
            page += 1
            time.sleep(1.2)
        return records[:count]

    def _search(self, keyword, page, cookie):
        q = urllib.parse.quote(keyword)
        url = (f"https://weibo.com/ajax/statuses/search"
               f"?q={q}&page={page}&pageid=weibo")
        req = urllib.request.Request(url, headers={
            "User-Agent": config.UA, "Referer": "https://weibo.com/",
            "Cookie": cookie, "X-Requested-With": "XMLHttpRequest"})
        try:
            with urllib.request.urlopen(req, timeout=25) as r:
                body = r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise LoginExpired("搜索接口返回 HTTP %d" % e.code) from e
            raise
        if "Sina Visitor System" in body[:2000]:
            raise LoginExpired("被跳转到新浪通行证验证页")
        try:
            j = json.loads(body)
        except Exception as e:  # noqa: BLE001
            raise LoginExpired("搜索接口返回非 JSON（登录态异常）") from e
        if not j.get("ok"):
            raise LoginExpired("搜索接口返回 ok=0")
        return j

    def _parse(self, st):
        mid = st.get("mid") or st.get("idstr") or st.get("id")
        user = st.get("user") or {}
        text = (st.get("text_raw") or st.get("text") or "").strip()
        if not text:
            return None
        created = st.get("created_at", "")
        try:
            pub = datetime.strptime(created, "%a %b %d %H:%M:%S %z %Y").strftime("%Y-%m-%d %H:%M:%S")
        except Exception:  # noqa: BLE001
            pub = created
        uid = str(user.get("id") or "")
        mblogid = str(st.get("mblogid") or mid or "")
        url = f"https://weibo.com/{uid}/{mblogid}" if uid and mblogid else ""
        return {
            "platform": "weibo",
            "title": text[:120],
            "author": user.get("screen_name", ""),
            "publish_time": pub,
            "duration_sec": 0,
            "play_count": None,
            "like_count": st.get("attitudes_count") or 0,
            "comment_count": st.get("comments_count") or 0,
            "share_count": st.get("reposts_count") or 0,
            "coin_count": None,
            "favorite_count": None,
            "danmaku_count": None,
            "url": url,
            "data_source": "real",
        }
