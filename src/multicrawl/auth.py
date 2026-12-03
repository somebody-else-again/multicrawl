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
                every=None, every_label="", require_all=False):
    """轮询等待登录态 cookie 出现，返回 cookies 或 None（超时）。
    every: 每轮可选回调（如页面状态日志/截图）。
    require_all: True 时要求 names 里**所有** cookie 都出现才算登录（快手用：
    userId + webday7_st 双 cookie），默认任一出现即算。
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            cookies = ctx.cookies(url)
        except Exception:
            cookies = []
        present = {c.get("name") for c in cookies}
        hit = names <= present if require_all else bool(names & present)
        if hit:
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


def _goto_or_raise(page, url, label):
    """打开登录页。导航失败单独报错，不与「扫码超时」混淆。"""
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
    except Exception as e:  # 导航失败：网络/DNS/证书，不是用户没扫码
        raise RuntimeError(f"{label}登录页打开失败（{type(e).__name__}: {str(e)[:120]}），请检查网络后重试") from e


def _open_login_page(browser, url, label):
    """新建非持久 context 并打开登录页，返回 (ctx, page)。"""
    ctx = browser.new_context(user_agent=config.UA, viewport=VIEWPORT)
    page = ctx.new_page()
    _goto_or_raise(page, url, label)
    return ctx, page


def _login_zhihu():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=config.BROWSER_CHANNEL, headless=False, args=ARGS)
        cookies = None
        try:
            ctx, page = _open_login_page(browser, "https://www.zhihu.com/signin", "知乎")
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
            ctx, page = _open_login_page(browser, "https://weibo.com/login.php", "微博")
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
            _goto_or_raise(page, "https://www.douyin.com/", "抖音")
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
            ctx, page = _open_login_page(browser, "https://www.xiaohongshu.com/explore", "小红书")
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
            _goto_or_raise(page, "https://www.kuaishou.com/?isHome=1", "快手")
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
                                  every=_diag, every_label="kuaishou",
                                  require_all=True)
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
        if e.code == 401:
            return False, "登录态已失效（HTTP 401）"
        # 403 在知乎多为 x-zse-96 签名/风控拦截（无浏览器指纹的 urllib 请求常见），
        # 不是登录失效；按「无法验证」处理，避免误清有效凭证
        return None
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

    判定三态：
    - data 非空            → (True, "")   有效
    - data 为空且无错误码 → (False, ...)  失效：该接口对**未登录** cookie 固定返回
      ``{"data": {}, ...}`` 或空，不是风控表现；原先这里一律放行，让验证形同虚设，
      错扫/过期的 cookie 也会被保存。
    - HTTP 401/403        → (False, ...)  失效
    - 其他网络异常        → None          不判定（不误伤登录流程）

    风控账号在这个接口通常仍有 data（只是搜索接口会返回 verify_*），所以把
    「无 data」判为失效不会误伤风控账号。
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
            # 未登录 cookie：接口返回 200 但 data 为空（可能带 error_code）
            err = data.get("error_code") or data.get("status_code") or ""
            desc = data.get("description") or data.get("status_msg") or ""
            return False, f"登录接口未返回用户信息（error_code={err} {desc}）".strip()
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
        # 实测未登录时网关直接 500（body: "create invoker failed, service: jarvis-gateway-default"），
        # 不是登录失效也不是网络故障——按「无法验证」放行会让错扫/漏扫的 cookie 被保存。
        # 但 502/503/504 这类上游故障也是 5xx，不能一并判失效，所以只认 500 且 body 像网关拒绝。
        if e.code == 500:
            body = ""
            try:
                body = e.read().decode("utf-8", "replace")[:120]
            except Exception:
                pass
            return False, f"selfinfo 返回 HTTP 500（{body or '网关异常，通常为未登录'}）"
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
    # 快手：登录页以 userId + kuaishou.server.webday7_st 双 cookie 出现为判据，
    # 持久 profile 也可复用，不再做额外接口探测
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


def _profile_has_cookies(profile_dir):
    """持久 profile 里是否存在浏览器 Cookies 库（Chromium 系在 Default/Network/Cookies，
    旧版在 Default/Cookies）。只看文件是否存在且非空，不解析内容。"""
    if not profile_dir or not os.path.isdir(profile_dir):
        return False
    for rel in (os.path.join("Default", "Network", "Cookies"),
                os.path.join("Default", "Cookies")):
        p = os.path.join(profile_dir, rel)
        try:
            if os.path.isfile(p) and os.path.getsize(p) > 0:
                return True
        except OSError:
            continue
    return False


def _remove_profiles(data, platform):
    """删除平台的持久化浏览器 profile（里面的旧 token 会污染下次登录检测）。

    返回 {profile_dir: 残留相对路径列表}。浏览器没关/文件只读时单个文件删不掉，
    rmtree 也会跳过——若残留的是 Cookies 文件，下次登录页仍会带出旧账号，
    所以要把残留打出来让用户知道先关浏览器。
    """
    leftovers = {}
    for profile_dir in _profile_dirs_for(data, platform):
        if not profile_dir or not os.path.isdir(profile_dir):
            continue
        for root, _dirs, files in os.walk(profile_dir):
            for fn in files:
                try:
                    os.remove(os.path.join(root, fn))
                except OSError:
                    pass
        shutil.rmtree(profile_dir, ignore_errors=True)
        if os.path.isdir(profile_dir):
            remain = [os.path.relpath(os.path.join(r, f), profile_dir)
                      for r, _d, fs in os.walk(profile_dir) for f in fs]
            leftovers[profile_dir] = remain
            log(f"[{platform}] profile 未删干净（{len(remain)} 个文件残留，"
                f"可能有浏览器窗口未关闭）：{profile_dir}")
    return leftovers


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
    扫码检测可能误读旧 token）；登录后用平台接口验证有效性。

    失败时的凭证处理：
    - 扫码超时 / 用户关窗 / handler 异常：**不动磁盘**（旧凭证与 expired 标记原样
      保留，状态不变），只把已删掉的 profile 目录视为已清理；
    - 验证失败：不保存刚扫到的无效 token，标记 expired 让 UI 显示「登录过期」。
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
    # 注意：这里不再提前 save。旧实现先落盘清空状态再弹扫码窗口，用户中途关窗
    # 就会把旧凭证和 expired 标记一起丢掉（状态从 ready/expired 变成 need_login）。
    try:
        patch = handler()
    except Exception:
        # 扫码未完成：磁盘上的旧凭证/标记保持原样；只有 profile 目录已被删，
        # 若旧登录态依赖它（快手/抖音持久 profile），状态会自然变成 need_login。
        log(f"[{platform}] 扫码登录未完成，保留原有登录态记录")
        raise
    creds = Credentials.from_dict({**data, **patch})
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
        # 先删 profile 再清字段：_remove_profiles 依赖 data 里的 kuaishou_profile_dir，
        # 先清字段会让自定义 profile 目录逃过清理
        for p in FIELD_MAP:
            _remove_profiles(data, p)
        for fields in FIELD_MAP.values():
            for f in fields:
                data[f] = ""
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
    # 快手 ready：有 cookie，或持久 profile 目录里确实有 Cookies 库（空目录不算——
    # 用户手动建过空目录、或上次 profile 没删干净，都不能当作已登录）
    ks_ready = bool(c.kuaishou_cookie)
    if not ks_ready and c.kuaishou_profile_dir and os.path.isdir(c.kuaishou_profile_dir):
        ks_ready = _profile_has_cookies(c.kuaishou_profile_dir)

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
