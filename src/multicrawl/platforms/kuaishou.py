# -*- coding: utf-8 -*-
"""快手采集器：Playwright 常驻 + 页面算 __NS_hxfalcon 签名 + httpx 直连。

登录态两种提供方式：
1. Credentials(kuaishou_profile_dir=...) —— Playwright 持久化登录态目录（推荐，已验证）；
2. Credentials(kuaishou_cookie=...) —— 直接给 Cookie 串（注入后加载页面）。
"""
import json
import os
import time
import urllib.parse
from datetime import datetime, timezone, timedelta

from .. import config
from ..auth import mark_expired
from ..base import BaseScraper
from ..config import get_cred

# 捕获快手页面内置签名环境（复用页面自身 JS，学习用途；来源 MediaCrawler）
KS_SIGN_CAPTURE_SCRIPT = """
(() => {
  if (window.__ks_realm) return;
  let done = false;
  const setter = function (v) {
    if (!done && this && typeof this === "object" && this !== window &&
        typeof this.$encode === "function" &&
        typeof this.$getCatVersion === "function") {
      done = true;
      window.__ks_realm = this;
      try { delete Object.prototype.caver; } catch (e) {}
    }
    Object.defineProperty(this, "caver", {
      value: v, writable: true, enumerable: true, configurable: true,
    });
  };
  try {
    Object.defineProperty(Object.prototype, "caver", { set: setter, configurable: true });
  } catch (e) {}
})();
"""


class KuaishouScraper(BaseScraper):
    platform = "kuaishou"
    METHODS = [
        {"id": "direct", "name": "页面算签名直连", "tier": 3},
        {"id": "mediacrawler", "name": "MediaCrawler", "tier": 4},
    ]
    MC_PLATFORM = "ks"

    def _search_direct(self, keyword, count=20, credentials=None, **kwargs):
        try:
            from playwright.sync_api import sync_playwright
            import httpx
        except ImportError as e:  # noqa: BLE001
            raise RuntimeError("快手需要 playwright + httpx：pip install playwright httpx") from e

        profile = get_cred(credentials, "kuaishou_profile_dir")
        cookie_str = get_cred(credentials, "kuaishou_cookie")
        if not profile and not cookie_str:
            raise RuntimeError(
                "快手需要登录态：Credentials(kuaishou_profile_dir=...)（Playwright 持久化目录）"
                "或 Credentials(kuaishou_cookie=...)；环境变量 MULTICRAWL_KUAISHOU_PROFILE / MULTICRAWL_KUAISHOU_COOKIE")
        headless = kwargs.get("headless", False)
        config.ensure_playwright_node()

        records = []
        browser = None
        with sync_playwright() as p:
            if profile and os.path.isdir(profile):
                ctx = p.chromium.launch_persistent_context(
                    profile, channel=config.BROWSER_CHANNEL, headless=headless, user_agent=config.UA,
                    viewport={"width": 1280, "height": 900},
                    args=["--disable-blink-features=AutomationControlled"])
            else:
                browser = p.chromium.launch(channel=config.BROWSER_CHANNEL, headless=headless,
                                            args=["--disable-blink-features=AutomationControlled"])
                ctx = browser.new_context(user_agent=config.UA)
                if cookie_str:
                    ctx.add_cookies(self._cookies_from_str(cookie_str))
            try:
                page = ctx.new_page()
                page.add_init_script(KS_SIGN_CAPTURE_SCRIPT)
                page.goto("https://www.kuaishou.com/?isHome=1", timeout=60000, wait_until="domcontentloaded")
                try:
                    page.wait_for_function("() => !!window.__ks_realm", timeout=20000)
                except Exception:
                    page.reload(wait_until="domcontentloaded")
                    page.wait_for_function("() => !!window.__ks_realm", timeout=20000)

                if not cookie_str:
                    cookies = ctx.cookies("https://www.kuaishou.com")
                    cookie_str = "; ".join(f"{c['name']}={c['value']}" for c in cookies)

                headers = {
                    "User-Agent": config.UA,
                    "Referer": "https://www.kuaishou.com/search/video?searchKey=" + urllib.parse.quote(keyword),
                    "Cookie": cookie_str,
                    "Content-Type": "application/json",
                }
                pcursor = "1"
                while len(records) < count and pcursor not in ("", "no_more"):
                    body = {"keyword": keyword, "pcursor": pcursor, "page": "search", "searchSessionId": ""}
                    try:
                        sign = self._sign(page, "/rest/v/search/feed", body)
                        url = ("https://www.kuaishou.com/rest/v/search/feed"
                               f"?__NS_hxfalcon={urllib.parse.quote(sign, safe='')}&caver=2")
                        body_str = json.dumps(body, separators=(",", ":"), ensure_ascii=False)
                        r = httpx.post(url, headers=headers, data=body_str, timeout=30)
                        j = r.json()
                    except Exception as e:  # noqa: BLE001
                        config.log(f"[kuaishou] pcursor={pcursor} 失败: {e}")
                        break
                    if j.get("result") != 1:
                        code = j.get("result")
                        config.log(f"[kuaishou] result={code}，停止")
                        if pcursor == "1":
                            # result≠1 没有公开的「登录失效」枚举：未登录、风控、
                            # 参数/签名错误都会走到这里。不能一律清凭证——只有响应里
                            # 明确带「登录」类文案（如「用户未登录」）才按失效处理。
                            desc = str(j.get("error_msg") or j.get("result_msg") or j.get("message") or "")
                            if any(w in desc for w in ("未登录", "登录", "login", "Login")):
                                mark_expired("kuaishou", f"接口返回 result={code}（{desc[:40]}）")
                                raise RuntimeError(
                                    "快手登录态已过期，已清除凭证，请重新扫码登录（UI 面板点「扫码登录」）")
                            raise RuntimeError(
                                f"快手接口返回 result={code}（{desc[:60] or '未登录、风控或签名异常'}），"
                                "登录态已保留。请稍后重试；若持续失败请重新扫码登录")
                        break
                    feeds = j.get("feeds") or []
                    if not feeds:
                        break
                    for f in feeds:
                        rec = self._parse(f)
                        if rec:
                            records.append(rec)
                            if len(records) >= count:
                                break
                    pcursor = j.get("pcursor", "")
                    time.sleep(1.0)
            finally:
                ctx.close()
                if browser:
                    browser.close()
        return records[:count]

    def _sign(self, page, uri, body):
        return page.evaluate(
            """([u, q, b]) => new Promise((resolve, reject) => {
                window.__ks_realm.call('$encode', [
                    { url: u, query: q, form: {}, requestBody: b },
                    { suc: s => resolve(s), err: e => reject(new Error(String(e))) }
                ]);
            })""",
            [uri, {"caver": 2}, body],
        )

    @staticmethod
    def _cookies_from_str(s):
        out = []
        for part in s.split(";"):
            part = part.strip()
            if not part or "=" not in part:
                continue
            k, _, v = part.partition("=")
            out.append({"name": k.strip(), "value": v.strip(),
                        "domain": ".kuaishou.com", "path": "/"})
        return out

    def _parse(self, f):
        ph = f.get("photo") or {}
        author = f.get("author") or {}
        cmt = f.get("comment") or {}
        caption = (ph.get("caption") or "").strip()
        if not caption:
            return None
        ts = ph.get("timestamp")
        pub = ""
        if ts:
            try:
                pub = datetime.fromtimestamp(ts / 1000, tz=timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")
            except Exception:
                pub = ""
        return {
            "platform": "kuaishou",
            "title": caption[:150],
            "author": author.get("name", ""),
            "publish_time": pub,
            "duration_sec": int((ph.get("duration") or 0) / 1000),
            "play_count": ph.get("viewCount") or 0,
            "like_count": ph.get("likeCount") or 0,
            "comment_count": cmt.get("count") if isinstance(cmt, dict) else None,
            "share_count": None,
            "coin_count": None,
            "favorite_count": ph.get("collectCount") or 0,
            "danmaku_count": None,
            "url": f"https://www.kuaishou.com/short-video/{ph.get('id', '')}",
            "data_source": "real",
        }
