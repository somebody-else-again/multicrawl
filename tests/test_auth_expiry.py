# -*- coding: utf-8 -*-
"""登录态过期自动清理：mark_expired / status 三态。"""
from pathlib import Path

import pytest
from multicrawl import config
from multicrawl.auth import mark_expired, status


def _save(creds):
    config.save_credentials(creds)


def test_mark_expired_clears_platform_fields(env):
    _save(config.Credentials(zhihu_cookie="abc"))

    st = mark_expired("zhihu", "cookie 过期")
    assert st["zhihu"]["state"] == "expired"
    assert st["zhihu"]["ready"] is False
    assert "过期" in st["zhihu"]["detail"]

    # 凭证字段已清、expired 已标记（持久化）
    cred = config.load_credentials()
    assert not cred.zhihu_cookie
    assert cred.expired.get("zhihu") == "cookie 过期"


def test_expired_flag_cleared_becomes_need_login(env):
    mark_expired("zhihu", "旧原因")
    cred = config.load_credentials()
    cred.expired.pop("zhihu", None)  # 模拟重新登录成功后清除标记
    config.save_credentials(cred)
    st = status()
    assert st["zhihu"]["state"] == "need_login"  # 无凭证且无 expired → 未登录


def test_status_three_states(env):
    _save(config.Credentials(zhihu_cookie="z_c0_token",
                             douyin_cookie="sessionid=xx"))

    st = status()
    # 有凭证 → ready
    assert st["zhihu"]["state"] == "ready"
    assert st["douyin"]["state"] == "ready"
    # 无凭证 → need_login
    assert st["weibo"]["state"] == "need_login"
    # bilibili 恒 ready
    assert st["bilibili"]["state"] == "ready"
    assert st["bilibili"]["ready"] is True

    # 过期 → expired
    mark_expired("zhihu", "过期了")
    st2 = status()
    assert st2["zhihu"]["state"] == "expired"
    assert st2["zhihu"]["ready"] is False
    # 其他平台不受影响
    assert st2["douyin"]["state"] == "ready"


def test_mark_expired_unknown_platform_noop(env):
    st = status()
    mark_expired("bilibili", "不应生效")  # bilibili 无需登录，不可过期
    st2 = status()
    assert st2["bilibili"]["state"] == "ready"
    assert st2 == st


# ---------- 扫码中途失败：不得丢掉旧凭证 ----------

def test_login_scan_aborted_keeps_old_credentials(env, monkeypatch):
    """扫码窗口被关 / 超时：磁盘上的旧凭证与 expired 标记必须原样保留。

    旧实现先 save 清空状态再弹窗，用户关窗后旧 cookie 和 expired 标记一起丢失，
    状态从 ready/expired 变成 need_login，UI 无法再提示「登录过期」。
    """
    import os
    import pytest
    from multicrawl import auth

    os.makedirs(config.DOUYIN_PROFILE, exist_ok=True)
    config.save_credentials(config.Credentials(
        douyin_cookie="old", douyin_ms_token="oldm",
        expired={"douyin": "上次的失效原因", "weibo": "微博"}))

    def abort_handler():
        raise RuntimeError("抖音扫码登录超时")
    monkeypatch.setitem(auth.LOGIN_HANDLERS, "douyin", abort_handler)
    monkeypatch.setattr(auth.config, "ensure_playwright_node", lambda: None)

    with pytest.raises(RuntimeError, match="超时"):
        auth.login("douyin")

    c = config.load_credentials()
    assert c.douyin_cookie == "old"          # 旧凭证保留
    assert c.douyin_ms_token == "oldm"
    assert c.expired["douyin"] == "上次的失效原因"   # 旧失效标记保留
    assert c.expired["weibo"] == "微博"             # 其他平台不受影响


def test_login_success_clears_expired_flag_and_saves(env, monkeypatch):
    """扫码成功：新凭证保存、本平台 expired 标记清除、其他平台标记保留。"""
    from multicrawl import auth

    config.save_credentials(config.Credentials(
        douyin_cookie="old", expired={"douyin": "旧", "weibo": "微博"}))
    monkeypatch.setitem(auth.LOGIN_HANDLERS, "douyin",
                        lambda: {"douyin_cookie": "fresh", "douyin_ms_token": "m"})
    monkeypatch.setitem(auth.VALIDATE_AFTER_LOGIN, "douyin", lambda patch: (True, ""))
    monkeypatch.setattr(auth.config, "ensure_playwright_node", lambda: None)

    creds = auth.login("douyin")
    assert creds.douyin_cookie == "fresh"
    c = config.load_credentials()
    assert c.douyin_cookie == "fresh"
    assert "douyin" not in c.expired
    assert c.expired["weibo"] == "微博"


# ---------- 登录态 cookie 判据 ----------

class _Ctx:
    def __init__(self, cookies):
        self._c = cookies

    def cookies(self, url):
        return [{"name": n} for n in self._c]


def test_wait_login_require_all_blocks_partial_cookies():
    """快手判据：userId 单独出现不算登录，必须与 webday7_st 同时出现。"""
    from multicrawl import auth

    monkey = _Ctx({"userId"})        # 只有 userId
    assert auth._wait_login(monkey, "u", {"kuaishou.server.webday7_st", "userId"},
                            timeout=0.01, interval=0, require_all=True) is None
    full = _Ctx({"userId", "kuaishou.server.webday7_st", "did"})
    assert auth._wait_login(full, "u", {"kuaishou.server.webday7_st", "userId"},
                            timeout=0.01, interval=0, require_all=True) is not None
    # 默认 any 语义不变（其他平台依赖）
    assert auth._wait_login(monkey, "u", {"userId"}, timeout=0.01, interval=0) is not None


def test_remove_profiles_reports_leftovers(env, monkeypatch):
    """profile 里有删不掉的文件（浏览器未关）时，返回残留清单而非静默。"""
    import os
    import stat
    from multicrawl import auth

    prof = os.path.join(env["tmp"], "locked_profile")
    os.makedirs(os.path.join(prof, "Default"))
    locked = os.path.join(prof, "Default", "locked")
    with open(locked, "w") as f:
        f.write("x")
    os.chmod(locked, stat.S_IREAD)        # 模拟被占用/只读

    try:
        left = auth._remove_profiles({"kuaishou_profile_dir": prof}, "kuaishou")
    finally:
        try:
            os.chmod(locked, stat.S_IWRITE)
        except OSError:
            pass
    assert prof in left
    assert any("locked" in p for p in left[prof])


# ---------- 探针：抖音无 data 判失效 ----------

class _Resp:
    def __init__(self, body):
        self.status = 200
        self._b = body

    def read(self):
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_douyin_probe_no_data_is_expired(monkeypatch):
    """/passport/web/user/login 返回 200 但 data 为空 → 失效（未登录 cookie 的固定表现）。"""
    from multicrawl import auth

    monkeypatch.setattr(auth.urllib.request, "urlopen",
                        lambda req, timeout: _Resp(b'{"data": {}, "error_code": 2001}'))
    ok, reason = auth._douyin_probe("sessionid=bad")
    assert ok is False and "未返回用户信息" in reason


def test_douyin_probe_has_data_ok(monkeypatch):
    from multicrawl import auth
    monkeypatch.setattr(auth.urllib.request, "urlopen",
                        lambda req, timeout: _Resp(b'{"data": {"user_id": "1"}}'))
    assert auth._douyin_probe("sessionid=good") == (True, "")


def test_douyin_probe_network_error_none(monkeypatch):
    from multicrawl import auth
    monkeypatch.setattr(auth.urllib.request, "urlopen",
                        lambda req, timeout: (_ for _ in ()).throw(TimeoutError("slow")))
    assert auth._douyin_probe("x") is None


# ---------- 剩余三平台（知乎 / 微博 / 小红书）探测与登录管理 ----------

def _http_error(code, body=b""):
    """真实 HTTPError（带 BytesIO fp，供 .read()），让 except HTTPError 能捕获。"""
    import io
    from urllib.error import HTTPError
    return HTTPError("https://example.invalid/api", code, "Err", {}, io.BytesIO(body))


def test_zhihu_probe_403_is_not_expired(monkeypatch):
    """知乎 403 多为 x-zse-96 风控/签名拦截，不能当登录失效清凭证。"""
    from multicrawl import auth
    monkeypatch.setattr(auth.urllib.request, "urlopen",
                        lambda req, timeout: (_ for _ in ()).throw(_http_error(403)))
    assert auth._zhihu_probe("z_c0=bad") is None


def test_zhihu_probe_401_expired(monkeypatch):
    from multicrawl import auth
    monkeypatch.setattr(auth.urllib.request, "urlopen",
                        lambda req, timeout: (_ for _ in ()).throw(_http_error(401)))
    ok, reason = auth._zhihu_probe("z_c0=bad")
    assert ok is False and "HTTP 401" in reason


def test_xhs_probe_500_is_expired(monkeypatch):
    """小红书 selfinfo 对未登录返回 500（网关 create invoker failed），原先判 None 放行。"""
    from multicrawl import auth
    monkeypatch.setattr(auth.urllib.request, "urlopen",
                        lambda req, timeout: (_ for _ in ()).throw(
                            _http_error(500, b"create invoker failed, service: jarvis-gateway-default")))
    ok, reason = auth._xhs_probe("web_session=bad")
    assert ok is False and "HTTP 500" in reason and "create invoker failed" in reason


def test_xhs_probe_502_network_none(monkeypatch):
    """5xx 且 body 不含「未登录」语义（如 502 Bad Gateway）仍返回 None，不误清。"""
    from multicrawl import auth
    monkeypatch.setattr(auth.urllib.request, "urlopen",
                        lambda req, timeout: (_ for _ in ()).throw(_http_error(502, b"<html>Bad Gateway</html>")))
    assert auth._xhs_probe("web_session=x") is None


def test_login_nav_failure_is_not_reported_as_scan_timeout(env, monkeypatch):
    """登录页打不开要报「打开失败」，不能误报成「扫码登录超时」让用户以为没扫码。"""
    import sys
    import types
    from multicrawl import auth

    class FakePage:
        def goto(self, url, **kw):
            raise TimeoutError("net::ERR_TIMED_OUT")

    class FakeCtx:
        def new_page(self):
            return FakePage()

    class FakeBrowser:
        def new_context(self, **kw):
            return FakeCtx()

        def close(self):
            pass

    class FakePW:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        chromium = type("C", (), {"launch": staticmethod(lambda **kw: FakeBrowser())})

    fake_pw = types.ModuleType("playwright")
    fake_sync = types.ModuleType("playwright.sync_api")
    fake_sync.sync_playwright = lambda: FakePW()
    monkeypatch.setitem(sys.modules, "playwright", fake_pw)
    monkeypatch.setitem(sys.modules, "playwright.sync_api", fake_sync)
    monkeypatch.setattr(auth.config, "ensure_playwright_node", lambda: None)

    with pytest.raises(RuntimeError, match="知乎登录页打开失败"):
        auth._login_zhihu()


def test_logout_all_removes_custom_ks_profile_before_clearing_fields(env):
    """logout('all') 必须先删 profile 再清字段，否则自定义 kuaishou_profile_dir 逃过清理。"""
    from multicrawl import auth
    prof = Path(env["tmp"]) / "custom_ks_profile"
    prof.mkdir()
    (prof / "Default").mkdir()
    (prof / "Default" / "Cookies").write_text("x")
    config.save_credentials(config.Credentials(kuaishou_profile_dir=str(prof), zhihu_cookie="z"))
    auth.logout("all")
    assert not prof.exists()
    c = config.load_credentials()
    assert c.zhihu_cookie == "" and c.kuaishou_profile_dir == "" and c.expired == {}


def test_status_ks_empty_profile_dir_is_not_ready(env):
    """快手 status：空 profile 目录不算已登录。"""
    from multicrawl import auth
    prof = Path(env["tmp"]) / "empty_ks_profile"
    prof.mkdir()
    config.save_credentials(config.Credentials(kuaishou_profile_dir=str(prof)))
    assert auth.status()["kuaishou"]["state"] == "need_login"
    # 有 Cookies 库才算 ready
    (prof / "Default").mkdir()
    (prof / "Default" / "Network").mkdir()
    (prof / "Default" / "Network" / "Cookies").write_text("db")
    assert auth.status()["kuaishou"]["state"] == "ready"
