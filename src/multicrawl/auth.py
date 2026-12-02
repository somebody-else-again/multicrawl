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
    save_credentials(creds)
    log(f"已保存 {platform} 登录态 -> {config.CREDENTIALS_FILE}")
    return creds


def logout(platform=None):
    """退出登录：清除指定平台（或全部平台）的登录态。

    :param platform: 平台 id；None 或 'all' 则清除全部
    :return: 更新后的 status()
    """
    creds = load_credentials()
    data = creds.to_dict()
    field_map = {
        "zhihu": ["zhihu_cookie"],
        "weibo": ["weibo_cookie"],
        "douyin": ["douyin_cookie", "douyin_ms_token"],
        "xiaohongshu": ["xhs_cookie"],
        "kuaishou": ["kuaishou_profile_dir", "kuaishou_cookie"],
    }
    if platform in (None, "all"):
        for fields in field_map.values():
            for f in fields:
                data[f] = ""
    elif platform in field_map:
        for f in field_map[platform]:
            data[f] = ""
    else:
        raise ValueError(f"不支持的平台 {platform!r}，可退出平台：{sorted(field_map)}")
    save_credentials(Credentials.from_dict(data))
    log(f"已退出登录：{platform or '全部'}")
    return status()


def status():
    """各平台登录态概览（供 UI/CLI 展示）。"""
    c = load_credentials()
    ks_ready = bool(c.kuaishou_cookie) or bool(
        c.kuaishou_profile_dir and os.path.isdir(c.kuaishou_profile_dir))
    return {
        "bilibili": {"need_login": False, "ready": True, "detail": "公开接口，无需登录"},
        "zhihu": {"need_login": True, "ready": bool(c.zhihu_cookie)},
        "weibo": {"need_login": True, "ready": bool(c.weibo_cookie)},
        "douyin": {"need_login": True, "ready": bool(c.douyin_cookie)},
        "xiaohongshu": {"need_login": True, "ready": bool(c.xhs_cookie)},
        "kuaishou": {"need_login": True, "ready": ks_ready},
    }
