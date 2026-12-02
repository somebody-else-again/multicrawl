# -*- coding: utf-8 -*-
"""扫码登录：Playwright 打开登录页 → 用户手机扫码 → 提取并持久化登录态。

登录态保存到用户目录 ``~/.multicrawl/``（credentials.json + browser_profile/）。
提示信息走 stderr（config.log），保证 JSON CLI 的 stdout 纯净。
"""
import os
import time

from . import config
from .config import Credentials, load_credentials, save_credentials, log

ARGS = ["--disable-blink-features=AutomationControlled"]
VIEWPORT = {"width": 1280, "height": 900}


def _cookie_header(cookies):
    return "; ".join(f"{c['name']}={c['value']}" for c in cookies)


def _wait_login(ctx, url, names, timeout=240, interval=2):
    """轮询等待登录态 cookie 出现，返回 cookies 或 None（超时）。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            cookies = ctx.cookies(url)
        except Exception:
            cookies = []
        if any(c.get("name") in names for c in cookies):
            return cookies
        time.sleep(interval)
    return None


def _login_zhihu():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=config.BROWSER_CHANNEL, headless=False, args=ARGS)
        cookies = None
        try:
            ctx = browser.new_context(user_agent=config.UA, viewport=VIEWPORT)
            page = ctx.new_page()
            page.goto("https://www.zhihu.com/signin", wait_until="domcontentloaded")
            log("请在浏览器中扫码登录知乎……")
            cookies = _wait_login(ctx, "https://www.zhihu.com", {"z_c0"})
        finally:
            browser.close()
    if not cookies:
        raise RuntimeError("知乎扫码登录超时")
    return {"zhihu_cookie": _cookie_header(cookies)}


def _login_weibo():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=config.BROWSER_CHANNEL, headless=False, args=ARGS)
        cookies = None
        try:
            ctx = browser.new_context(user_agent=config.UA, viewport=VIEWPORT)
            page = ctx.new_page()
            page.goto("https://weibo.com/login.php", wait_until="domcontentloaded")
            log("请在浏览器中扫码登录微博……")
            cookies = _wait_login(ctx, "https://weibo.com", {"SUB"})
        finally:
            browser.close()
    if not cookies:
        raise RuntimeError("微博扫码登录超时")
    return {"weibo_cookie": _cookie_header(cookies)}


def _login_douyin():
    from playwright.sync_api import sync_playwright
    profile = config.BROWSER_PROFILE
    os.makedirs(profile, exist_ok=True)
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            profile, channel=config.BROWSER_CHANNEL, headless=False, user_agent=config.UA,
            viewport=VIEWPORT, args=ARGS)
        cookies = None
        ms_token = ""
        try:
            page = ctx.new_page()
            page.goto("https://www.douyin.com/", wait_until="domcontentloaded")
            log("请在浏览器中扫码登录抖音……")
            cookies = _wait_login(ctx, "https://www.douyin.com", {"sessionid"})
            if cookies:
                ms_token = page.evaluate("localStorage.getItem('xmst') || ''")
        finally:
            ctx.close()
    if not cookies:
        raise RuntimeError("抖音扫码登录超时")
    return {"douyin_cookie": _cookie_header(cookies), "douyin_ms_token": ms_token}


def _login_xiaohongshu():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=config.BROWSER_CHANNEL, headless=False, args=ARGS)
        cookies = None
        try:
            ctx = browser.new_context(user_agent=config.UA, viewport=VIEWPORT)
            page = ctx.new_page()
            page.goto("https://www.xiaohongshu.com/explore", wait_until="domcontentloaded")
            log("请在浏览器中扫码登录小红书……")
            cookies = _wait_login(ctx, "https://www.xiaohongshu.com", {"web_session"})
        finally:
            browser.close()
    if not cookies:
        raise RuntimeError("小红书扫码登录超时")
    return {"xhs_cookie": _cookie_header(cookies)}


def _login_kuaishou():
    from playwright.sync_api import sync_playwright
    profile = config.BROWSER_PROFILE
    os.makedirs(profile, exist_ok=True)
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            profile, channel=config.BROWSER_CHANNEL, headless=False, user_agent=config.UA,
            viewport=VIEWPORT, args=ARGS)
        cookies = None
        try:
            page = ctx.new_page()
            page.goto("https://www.kuaishou.com/?isHome=1", wait_until="domcontentloaded")
            log("请在浏览器中扫码登录快手……")
            cookies = _wait_login(ctx, "https://www.kuaishou.com", {"userId"})
        finally:
            ctx.close()
    if not cookies:
        raise RuntimeError("快手扫码登录超时（未检测到登录态 userId）")
    return {"kuaishou_profile_dir": profile}


LOGIN_HANDLERS = {
    "zhihu": _login_zhihu,
    "weibo": _login_weibo,
    "douyin": _login_douyin,
    "xiaohongshu": _login_xiaohongshu,
    "kuaishou": _login_kuaishou,
}

# 各平台的凭证字段（退出登录 / 登录态失效时清空）
FIELD_MAP = {
    "zhihu": ["zhihu_cookie"],
    "weibo": ["weibo_cookie"],
    "douyin": ["douyin_cookie", "douyin_ms_token"],
    "xiaohongshu": ["xhs_cookie"],
    "kuaishou": ["kuaishou_profile_dir", "kuaishou_cookie"],
}


def login(platform):
    """扫码登录指定平台，持久化登录态，返回更新后的 Credentials。"""
    if platform == "bilibili":
        log("B站无需登录，公开接口可直接采集。")
        return load_credentials()
    config.ensure_playwright_node()
    handler = LOGIN_HANDLERS.get(platform)
    if handler is None:
        raise ValueError(f"不支持的平台 {platform!r}，可登录平台：{sorted(LOGIN_HANDLERS)}")
    patch = handler()
    creds = Credentials.from_dict({**load_credentials().to_dict(), **patch})
    expired = dict(creds.expired or {})
    expired.pop(platform, None)          # 登录成功：清除该平台的失效标记
    creds.expired = expired
    save_credentials(creds)
    log(f"已保存 {platform} 登录态 -> {config.CREDENTIALS_FILE}")
    return creds


def logout(platform=None):
    """退出登录：清除指定平台（或全部平台）的登录态。

    :param platform: 平台 id；None 或 'all' 则清除全部
    :return: 更新后的 status()
    """
    data = load_credentials().to_dict()
    expired = dict(data.get("expired") or {})
    if platform in (None, "all"):
        for fields in FIELD_MAP.values():
            for f in fields:
                data[f] = ""
        expired = {}
    elif platform in FIELD_MAP:
        for f in FIELD_MAP[platform]:
            data[f] = ""
        expired.pop(platform, None)
    else:
        raise ValueError(f"不支持的平台 {platform!r}，可退出平台：{sorted(FIELD_MAP)}")
    data["expired"] = expired
    save_credentials(Credentials.from_dict(data))
    log(f"已退出登录：{platform or '全部'}")
    return status()


def mark_expired(platform, reason=""):
    """记录登录态失效：清空该平台凭证并写入 expired 标记，返回最新 status()。

    各平台采集时确认「cookie / token 已失效」后调用，UI 据此显示「登录过期」
    而不是「未登录」，提示用户重新扫码。
    """
    if platform not in FIELD_MAP:
        return status()
    data = load_credentials().to_dict()
    for f in FIELD_MAP[platform]:
        data[f] = ""
    expired = dict(data.get("expired") or {})
    expired[platform] = reason or "登录态已过期，请重新扫码登录"
    data["expired"] = expired
    save_credentials(Credentials.from_dict(data))
    log(f"[{platform}] 登录态失效，已清除凭证（{expired[platform]}）")
    return status()


def status():
    """各平台登录态概览（供 UI/CLI 展示）。

    每项：``need_login``（是否必须登录）、``ready``（凭证是否齐全，兼容旧 UI）、
    ``state``（``ready`` | ``expired`` | ``need_login``）、``detail``（说明/失效原因）。
    """
    c = load_credentials()
    expired = dict(c.expired or {})
    ks_ready = bool(c.kuaishou_cookie) or bool(
        c.kuaishou_profile_dir and os.path.isdir(c.kuaishou_profile_dir))

    def item(platform, ready):
        reason = expired.get(platform) or ""
        if reason:
            return {"need_login": True, "ready": False, "state": "expired",
                    "detail": reason}
        if ready:
            return {"need_login": True, "ready": True, "state": "ready", "detail": ""}
        return {"need_login": True, "ready": False, "state": "need_login", "detail": ""}

    return {
        "bilibili": {"need_login": False, "ready": True, "state": "ready",
                     "detail": "公开接口，无需登录"},
        "zhihu": item("zhihu", bool(c.zhihu_cookie)),
        "weibo": item("weibo", bool(c.weibo_cookie)),
        "douyin": item("douyin", bool(c.douyin_cookie)),
        "xiaohongshu": item("xiaohongshu", bool(c.xhs_cookie)),
        "kuaishou": item("kuaishou", ks_ready),
    }
