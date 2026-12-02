# -*- coding: utf-8 -*-
"""扫码登录：Playwright 打开登录页 → 用户手机扫码 → 提取并持久化登录态。

登录态保存到用户目录 ``~/.multicrawl/``（credentials.json + browser_profile/）。
提示信息走 stderr（config.log），保证 JSON CLI 的 stdout 纯净。
"""
import json
import os
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request

from . import config
from .config import Credentials, load_credentials, save_credentials, log

ARGS = ["--disable-blink-features=AutomationControlled"]
VIEWPORT = {"width": 1280, "height": 900}


def _cookie_header(cookies):
    return "; ".join(f"{c['name']}={c['value']}" for c in cookies)


def _wait_login(ctx, url, names, timeout=240, interval=2, page=None,
                every=None, every_label=""):
    """轮询等待登录态 cookie 出现，返回 cookies 或 None（超时）。
    every: 每轮可选回调（如页面状态日志/截图）。
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            cookies = ctx.cookies(url)
        except Exception:
            cookies = []
        if any(c.get("name") in names for c in cookies):
            return cookies
        if every is not None:
            try:
                every(page, cookies, every_label)
            except Exception:
                pass
        time.sleep(interval)
    return None


def _wait_login2(ctx, url, names, page=None, js=None, timeout=240, interval=2):
    """轮询等待登录态：目标 cookie 出现 或 页面 JS 判据为真（如抖音的
    localStorage HasUserLogin=="1"，见 MediaCrawler douyin/login.py
    check_login_state）。返回 cookies 或 None（超时）。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            cookies = ctx.cookies(url)
        except Exception:
            cookies = []
        if any(c.get("name") in names for c in cookies):
            return cookies
        if page is not None and js:
            try:
                if page.evaluate(js):
                    return cookies
            except Exception:
                pass
        time.sleep(interval)
    return None


def _ensure_login_dialog(page):
    """主动点击「登录」按钮弹出二维码（抖音/快手首页不会自动弹登录框，
    参考 MediaCrawler 的 popup_login_dialog/login_by_qrcode）。

    实测：快手的 Playwright 点击会被页面空 div 拦截（subtree intercepts
    pointer events），此时退化为 JS 直派发 el.click()（取最后一个可见的
    精确文本「登录」元素，通常是外层可点容器）。
    """
    # 1) 先关掉首页引导弹窗（如快手的「精彩推荐更懂你」），避免遮挡
    for text in ("知道了", "我知道了"):
        try:
            el = page.locator(f"text={text}").first
            if el.count() > 0 and el.is_visible():
                el.click(timeout=1500)
                time.sleep(1)
                break
        except Exception:
            continue
    # 2) 正常点击「登录」
    for selector in ("xpath=//p[text()='登录']", "xpath=//span[text()='登录']", "text=登录"):
        try:
            el = page.locator(selector).first
            if el.count() > 0 and el.is_visible():
                el.click(timeout=2000)
                time.sleep(1)
                return
        except Exception:
            break
    # 3) JS 直派发（绕过拦截 div）
    try:
        page.evaluate(
            "() => {"
            "  const cands = [...document.querySelectorAll('p,button,span,div')]"
            "    .filter(e => e.textContent.trim() === '登录' && e.offsetParent !== null);"
            "  if (!cands.length) return false;"
            "  cands[cands.length - 1].click();"
            "  return true;"
            "}")
        time.sleep(1)
    except Exception:
        pass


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
    profile = config.DOUYIN_PROFILE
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
            page.wait_for_timeout(4000)
            _ensure_login_dialog(page)
            for text in ("知道了", "我知道了"):
                try:
                    el = page.locator(f"text={text}").first
                    if el.count() > 0 and el.is_visible():
                        el.click(timeout=1500)
                        time.sleep(1)
                except Exception:
                    continue
            # 登录成功标志（MediaCrawler 判据）：localStorage HasUserLogin=="1" 或 cookie sessionid
            cookies = _wait_login2(
                ctx, "https://www.douyin.com", {"sessionid"},
                page=page, js="() => localStorage.getItem('HasUserLogin') === '1'",
                timeout=300)
            if cookies:
                # 扫码成功后页面会跳转，page.evaluate 可能撞上导航抛
                # "Execution context was destroyed"；先试 evaluate，失败则从
                # storage_state（不经过页面执行上下文）读 localStorage。
                ms_token = ""
                try:
                    ms_token = page.evaluate("localStorage.getItem('xmst') || ''")
                except Exception:
                    pass
                if not ms_token:
                    try:
                        st = ctx.storage_state()
                        for origin in st.get("origins") or []:
                            if "douyin" in origin.get("origin", ""):
                                for item in origin.get("localStorage") or []:
                                    if item.get("name") == "xmst":
                                        ms_token = item.get("value") or ""
                                        break
                                if ms_token:
                                    break
                    except Exception:
                        pass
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
    profile = config.KUAISHOU_PROFILE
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
            # 等首页完全渲染 + 延迟出现的引导弹窗（「精彩推荐更懂你」）先弹出
            page.wait_for_timeout(4000)
            _ensure_login_dialog(page)
            # 点登录后可能又弹引导弹窗，再关一次，避免盖住二维码
            for text in ("知道了", "我知道了"):
                try:
                    el = page.locator(f"text={text}").first
                    if el.count() > 0 and el.is_visible():
                        el.click(timeout=1500)
                        time.sleep(1)
                except Exception:
                    continue
            # 诊断：每 10 秒记录 cookie 名单 + 截图（登录调试用，稳定后可关）
            seen = set()

            def _diag(_page, _cookies, label):
                names = [c.get("name") for c in _cookies]
                new = [n for n in names if n not in seen]
                if new:
                    seen.update(new)
                    log(f"[{label}] 新 cookie: {new}；当前 {len(names)} 个")
                try:
                    _page.screenshot(path=os.path.join(
                        config.USER_DATA_DIR, "ks_login_wait.png"))
                except Exception:
                    pass

            # 新网页版登录态标志（实测 2026-12）：扫码成功后出现
            # userId + kuaishou.server.webday7_st/_ph（未登录只有 8 个匿名
            # cookie，无 userId）。旧版 passToken 已不再出现，勿再等它。
            cookies = _wait_login(ctx, "https://www.kuaishou.com",
                                  {"kuaishou.server.webday7_st", "userId"},
                                  timeout=300, interval=5, page=page,
                                  every=_diag, every_label="kuaishou")
        finally:
            ctx.close()
    if not cookies:
        raise RuntimeError("快手扫码登录超时（未检测到登录态 cookie）")
    return {"kuaishou_profile_dir": profile,
            "kuaishou_cookie": _cookie_header(cookies)}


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


def _zhihu_probe(cookie):
    """知乎登录态验证：/api/v4/me 有效返回 uid；失效是 HTTP 401。"""
    req = urllib.request.Request(
        "https://www.zhihu.com/api/v4/me?include=email,is_active,is_bind_phone",
        headers={"User-Agent": config.UA, "Referer": "https://www.zhihu.com/",
                 "Cookie": cookie})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            if r.status != 200:
                return False, f"接口返回 HTTP {r.status}"
            data = json.loads(r.read().decode("utf-8", "replace"))
            return (True, "") if data.get("id") else (False, f"返回体无登录信息：{str(data)[:100]}")
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return False, "登录态已失效（HTTP %d）" % e.code
        return None  # 其他状态码：网络/风控，不判定失效
    except Exception:
        return None


def _weibo_probe(cookie):
    """微博登录态验证：主站 ajax 搜索带失效 cookie 会返回 Sina Visitor System 页面。"""
    q = urllib.parse.quote("test")
    req = urllib.request.Request(
        f"https://weibo.com/ajax/statuses/search?q={q}&page=1&pageid=weibo",
        headers={"User-Agent": config.UA, "Referer": "https://weibo.com/",
                 "Cookie": cookie, "X-Requested-With": "XMLHttpRequest"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            body = r.read().decode("utf-8", "replace")[:2000]
            if "Sina Visitor System" in body:
                return False, "登录态已失效（被跳转到新浪通行证验证页）"
            try:
                data = json.loads(body)
            except Exception:
                return False, "搜索接口返回了非 JSON 响应（登录态异常）"
            if not data.get("ok"):
                return False, f"搜索接口返回 ok=0（{str(data)[:120]}）"
            return True, ""
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return False, "登录态已失效（HTTP %d）" % e.code
        return None
    except Exception:
        return None


def _douyin_probe(cookie):
    """抖音登录态验证：登录接口 /passport/web/user/login 返回 data 即有效。

    注意：风控账号即使 cookie 有效，该接口也可能无 data（或返回验证提示）。
    因此「无 data」不判失效（返回 True 放行），只在接口明确返回 401/403 时判失效，
    避免把刚扫好的有效凭证误清除。
    """
    req = urllib.request.Request(
        "https://www.douyin.com/passport/web/user/login/",
        headers={"User-Agent": config.UA, "Referer": "https://www.douyin.com/",
                 "Cookie": cookie})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            if r.status != 200:
                return False, f"登录接口返回 HTTP {r.status}"
            data = json.loads(r.read().decode("utf-8", "replace"))
            if data.get("data"):
                return True, ""
            # 风控/未返回用户信息：不误杀（sessionid 已出现即视为登录完成）
            return True, ""
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return False, "登录态已失效（HTTP %d）" % e.code
        return None
    except Exception:
        return None


def _xhs_probe(cookie):
    """小红书登录态验证：selfinfo 接口 data.user_id 存在即有效。"""
    req = urllib.request.Request(
        "https://www.xiaohongshu.com/api/sns/web/v1/user/selfinfo",
        headers={"User-Agent": config.UA, "Referer": "https://www.xiaohongshu.com/",
                 "Cookie": cookie})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            if r.status != 200:
                return False, f"selfinfo 返回 HTTP {r.status}"
            data = json.loads(r.read().decode("utf-8", "replace"))
            user = (data.get("data") or {}).get("user") or data.get("data") or {}
            if user.get("user_id") or user.get("userid"):
                return True, ""
            return False, f"selfinfo 无用户信息：{str(data)[:100]}"
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return False, "登录态已失效（HTTP %d）" % e.code
        return None
    except Exception:
        return None


# 平台 -> 登录后有效性验证函数：返回 (ok, reason) 判定登录成功；
# 返回 None 表示「无法验证（网络故障等）」，不因验证失败而丢掉已保存的登录态。
VALIDATE_AFTER_LOGIN = {
    "zhihu": lambda patch: _zhihu_probe(patch.get("zhihu_cookie", "")),
    "weibo": lambda patch: _weibo_probe(patch.get("weibo_cookie", "")),
    "douyin": lambda patch: _douyin_probe(patch.get("douyin_cookie", "")),
    "xiaohongshu": lambda patch: _xhs_probe(patch.get("xhs_cookie", "")),
    # 快手：登录页等待 passToken 出现即确认登录态，不做额外探测
    "kuaishou": lambda patch: (True, ""),
}


def _profile_dirs_for(data, platform):
    """该平台登录用的持久化浏览器 profile 目录集合（抖音/快手已分拆为独立目录）。"""
    dirs = set()
    if platform == "douyin":
        dirs.add(config.DOUYIN_PROFILE)
    elif platform == "kuaishou":
        dirs.add(config.KUAISHOU_PROFILE)
        if data.get("kuaishou_profile_dir"):
            dirs.add(data["kuaishou_profile_dir"])
    # 历史遗留的共享目录：两个平台都不再用它，但清理时顺手移除（旧版本曾写在这里）
    dirs.add(config.BROWSER_PROFILE)
    return dirs


def _remove_profiles(data, platform):
    """删除平台的持久化浏览器 profile（里面的旧 token 会污染下次登录检测）。"""
    for profile_dir in _profile_dirs_for(data, platform):
        if profile_dir and os.path.isdir(profile_dir):
            for root, _dirs, files in os.walk(profile_dir):
                for fn in files:
                    try:
                        os.remove(os.path.join(root, fn))
                    except OSError:
                        pass
            try:
                shutil.rmtree(profile_dir, ignore_errors=True)
            except Exception:
                pass


def _clear_platform(data, platform):
    """清空一个平台的全部登录态（凭证字段 + 持久化 profile 目录 + expired 标记）。"""
    # 先删持久化 profile（要在字段清空前读目录路径），
    # 旧 token 会让登录页自动带出失效账号，扫码时检测到的是旧 cookie 而非新登录态
    _remove_profiles(data, platform)
    for f in FIELD_MAP.get(platform, []):
        data[f] = ""


def login(platform):
    """扫码登录指定平台，持久化登录态，返回更新后的 Credentials。

    登录前清空该平台旧登录态（旧 cookie 会让登录页自动带出失效账号，
    扫码检测可能误读旧 token）；登录后用平台接口验证有效性，验证失败
    则回滚（不保存、不破坏已有凭证）。
    """
    if platform == "bilibili":
        log("B站无需登录，公开接口可直接采集。")
        return load_credentials()
    config.ensure_playwright_node()
    handler = LOGIN_HANDLERS.get(platform)
    if handler is None:
        raise ValueError(f"不支持的平台 {platform!r}，可登录平台：{sorted(LOGIN_HANDLERS)}")
    data = load_credentials().to_dict()
    _clear_platform(data, platform)       # 登录前清旧 token（防止旧 cookie 被误识别）
    expired = dict(data.get("expired") or {})
    expired.pop(platform, None)           # 只清当前平台的失效标记，其他平台不受影响
    data["expired"] = expired
    save_credentials(Credentials.from_dict(data))
    patch = handler()
    creds = Credentials.from_dict({**load_credentials().to_dict(), **patch})
    expired = dict(creds.expired or {})
    expired.pop(platform, None)          # 登录成功：清除该平台的失效标记
    creds.expired = expired
    validator = VALIDATE_AFTER_LOGIN.get(platform)
    ok, reason = (True, "")
    if validator is not None:
        result = validator(patch)
        if result is not None:
            ok, reason = result
    if not ok:
        # 验证失败：清掉刚扫到但无效的登录态（防止过期 token 残留被下次误识别），
        # 标记失效，让 UI 显示「登录过期」并提示重新扫码。
        data = creds.to_dict()
        _clear_platform(data, platform)
        data["expired"] = dict(data.get("expired") or {})
        data["expired"][platform] = reason
        save_credentials(Credentials.from_dict(data))
        log(f"[{platform}] 登录态验证失败：{reason}")
        raise RuntimeError(
            f"{platform} 登录态验证失败：{reason}。请重新扫码登录（UI 面板点「扫码登录」）")
    save_credentials(creds)
    log(f"已保存 {platform} 登录态 -> {config.CREDENTIALS_FILE}")
    return creds


def logout(platform=None):
    """退出登录：清除指定平台（或全部平台）的登录态。

    :param platform: 平台 id；None 或 'all' 则清除全部
    :return: 更新后的 status()
    """
    data = load_credentials().to_dict()
    if platform in (None, "all"):
        for fields in FIELD_MAP.values():
            for f in fields:
                data[f] = ""
        for p in FIELD_MAP:
            _remove_profiles(data, p)
        expired = {}
    elif platform in FIELD_MAP:
        _clear_platform(data, platform)
        expired = dict(data.get("expired") or {})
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
    # 凭证字段 + 持久化 profile（旧 token 残留会让登录页自动带出失效账号）
    _clear_platform(data, platform)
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
