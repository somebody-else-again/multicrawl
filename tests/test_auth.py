# -*- coding: utf-8 -*-
"""auth.py 的离线单元测试：cookie 头、logout/mark_expired/status 三态、login 参数校验。"""
import os
import time

import pytest

from multicrawl import auth, config


# ---------- 工具函数 ----------

def test_cookie_header():
    cookies = [{"name": "a", "value": "1"}, {"name": "b", "value": "2"}]
    assert auth._cookie_header(cookies) == "a=1; b=2"


def _freeze_time(monkeypatch):
    """把 time.time 换成可推进的假时钟，避免死循环且可模拟超时。"""
    clock = {"t": 0}

    def fake_time():
        clock["t"] += 1
        return clock["t"]

    monkeypatch.setattr(auth.time, "time", fake_time)
    monkeypatch.setattr(auth.time, "sleep", lambda s: None)
    return clock


def test_wait_login_timeout(monkeypatch):
    class FakeCtx:
        def cookies(self, url):
            return []

    _freeze_time(monkeypatch)
    assert auth._wait_login(FakeCtx(), "https://x", {"z_c0"}, timeout=3, interval=0.1) is None


def test_wait_login_success(monkeypatch):
    calls = {"n": 0}

    class FakeCtx:
        def cookies(self, url):
            calls["n"] += 1
            if calls["n"] >= 3:
                return [{"name": "z_c0", "value": "v"}]
            return []

    _freeze_time(monkeypatch)
    cookies = auth._wait_login(FakeCtx(), "https://x", {"z_c0"}, timeout=5, interval=0.1)
    assert cookies == [{"name": "z_c0", "value": "v"}]


def test_wait_login_cookies_exception(monkeypatch):
    class BadCtx:
        def cookies(self, url):
            raise RuntimeError("no")

    _freeze_time(monkeypatch)
    assert auth._wait_login(BadCtx(), "https://x", {"z_c0"}, timeout=3, interval=0.1) is None


# ---------- login 参数校验（不启动浏览器） ----------

def test_login_bilibili_no_browser(env):
    creds = auth.login("bilibili")
    assert isinstance(creds, config.Credentials)


def test_login_unknown_platform(env):
    with pytest.raises(ValueError):
        auth.login("notexist")


def test_login_handlers_complete():
    assert set(auth.LOGIN_HANDLERS) == {"zhihu", "weibo", "douyin", "xiaohongshu", "kuaishou"}


# ---------- logout ----------

def test_logout_single_platform(env):
    config.save_credentials(config.Credentials(
        zhihu_cookie="z", weibo_cookie="w", expired={"zhihu": "过期"}))
    st = auth.logout("zhihu")
    c = config.load_credentials()
    assert c.zhihu_cookie == ""
    assert c.weibo_cookie == "w"  # 其他平台不受影响
    assert "zhihu" not in c.expired
    assert st["zhihu"]["state"] == "need_login"
    assert st["weibo"]["state"] == "ready"


def test_logout_all(env):
    config.save_credentials(config.Credentials(
        zhihu_cookie="z", weibo_cookie="w", expired={"douyin": "风控"}))
    auth.logout("all")
    c = config.load_credentials()
    assert c.zhihu_cookie == "" and c.weibo_cookie == ""
    assert c.expired == {}


def test_logout_unknown_platform(env):
    with pytest.raises(ValueError):
        auth.logout("notexist")


def test_logout_bilibili(env):
    # bilibili 不在 FIELD_MAP，logout 直接抛 ValueError（与 mark_expired 的 noop 不同）
    with pytest.raises(ValueError):
        auth.logout("bilibili")


# ---------- mark_expired ----------

def test_mark_expired_clears_and_marks(env):
    config.save_credentials(config.Credentials(douyin_cookie="d", douyin_ms_token="m"))
    st = auth.mark_expired("douyin", "风控 verify_check")
    c = config.load_credentials()
    assert c.douyin_cookie == "" and c.douyin_ms_token == ""
    assert c.expired == {"douyin": "风控 verify_check"}
    assert st["douyin"]["state"] == "expired"
    assert st["douyin"]["detail"] == "风控 verify_check"


def test_mark_expired_bilibili_noop(env):
    st = auth.mark_expired("bilibili")
    assert config.load_credentials().expired == {}
    assert st["bilibili"]["state"] == "ready"


def test_mark_expired_unknown_noop(env):
    assert auth.mark_expired("notexist")["zhihu"]["state"] == "need_login"


# ---------- status 三态 ----------

def test_status_three_states(env):
    config.save_credentials(config.Credentials(
        zhihu_cookie="z", weibo_cookie="w", douyin_cookie="d",
        expired={"douyin": "风控"}))
    st = auth.status()
    assert st["bilibili"]["state"] == "ready"
    assert st["bilibili"]["need_login"] is False
    assert st["zhihu"]["state"] == "ready"
    assert st["weibo"]["state"] == "ready"
    assert st["douyin"]["state"] == "expired"  # expired 标记覆盖 ready
    assert st["douyin"]["ready"] is False
    assert st["xiaohongshu"]["state"] == "need_login"
    assert st["kuaishou"]["state"] == "need_login"


def test_status_kuaishou_cookie_or_dir(env):
    config.save_credentials(config.Credentials(kuaishou_cookie="k"))
    assert auth.status()["kuaishou"]["state"] == "ready"
    d = os.path.join(env["tmp"], "profile")
    os.makedirs(os.path.join(d, "Default", "Network"))
    with open(os.path.join(d, "Default", "Network", "Cookies"), "w") as f:
        f.write("sqlite")
    config.save_credentials(config.Credentials(kuaishou_profile_dir=d))
    assert auth.status()["kuaishou"]["state"] == "ready"
    # 空目录不算登录（旧版只看目录存在，手动建过空目录就会误显示 ready）
    empty = os.path.join(env["tmp"], "empty_profile")
    os.makedirs(empty)
    config.save_credentials(config.Credentials(kuaishou_profile_dir=empty))
    assert auth.status()["kuaishou"]["state"] == "need_login"
    config.save_credentials(config.Credentials(kuaishou_profile_dir=os.path.join(env["tmp"], "nope")))
    assert auth.status()["kuaishou"]["state"] == "need_login"


def test_login_clears_expired_flag(env, monkeypatch):
    # 模拟 handler 返回 patch，验证 login() 合并 + 清 expired 逻辑
    config.save_credentials(config.Credentials(zhihu_cookie="", expired={"zhihu": "过期"}))
    monkeypatch.setitem(auth.LOGIN_HANDLERS, "zhihu", lambda: {"zhihu_cookie": "new"})
    # 验证器走真实网络，离线测试里固定为成功
    monkeypatch.setitem(auth.VALIDATE_AFTER_LOGIN, "zhihu", lambda patch: (True, ""))
    creds = auth.login("zhihu")
    assert creds.zhihu_cookie == "new"
    assert "zhihu" not in creds.expired
    assert auth.status()["zhihu"]["state"] == "ready"


# ---------- login 前清理旧凭证 / profile 目录 ----------

def test_clear_platform_removes_profile_dir(env):
    # 抖音用独立 profile（config.DOUYIN_PROFILE），旧 token 必须清掉
    prof = config.DOUYIN_PROFILE
    os.makedirs(prof)
    with open(os.path.join(prof, "Cookies"), "w", encoding="utf-8") as f:
        f.write("old")
    auth._clear_platform({"douyin_cookie": "d", "douyin_ms_token": "m"}, "douyin")
    assert not os.path.exists(prof)


def test_clear_platform_kuaishou_profile_dirs(env):
    # kuaishou 清独立 profile 与凭证里记录的 kuaishou_profile_dir
    prof = config.KUAISHOU_PROFILE
    ks = os.path.join(env["tmp"], "ks")
    for d in (prof, ks):
        os.makedirs(d)
        with open(os.path.join(d, "Cookies"), "w", encoding="utf-8") as f:
            f.write("old")
    auth._clear_platform({"kuaishou_profile_dir": ks}, "kuaishou")
    assert not os.path.exists(prof) and not os.path.exists(ks)


def test_clear_platform_does_not_touch_other_profile(env):
    # 抖音/快手 profile 已分拆：清抖音不能动快手 profile
    for d in (config.DOUYIN_PROFILE, config.KUAISHOU_PROFILE):
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "Cookies"), "w", encoding="utf-8") as f:
            f.write("old")
    auth._clear_platform({"douyin_cookie": "d"}, "douyin")
    assert not os.path.exists(config.DOUYIN_PROFILE)          # 抖音 profile 删除
    assert os.path.exists(config.KUAISHOU_PROFILE)            # 快手 profile 保留


def test_login_clears_old_credentials_before_scan(env, monkeypatch):
    # 扫码前必须清掉旧 cookie，否则 _wait_login 会把旧 token 误认成新登录态
    os.makedirs(config.DOUYIN_PROFILE, exist_ok=True)
    config.save_credentials(config.Credentials(
        douyin_cookie="old", douyin_ms_token="oldm",
        expired={"weibo": "微博之前就失效了"}))
    seen = {}
    monkeypatch.setitem(auth.LOGIN_HANDLERS, "douyin", lambda: {"douyin_cookie": "fresh"})
    monkeypatch.setitem(auth.VALIDATE_AFTER_LOGIN, "douyin", lambda patch: (True, ""))

    def fake_clear(data, platform):
        seen["platform"] = platform
        seen["old_douyin_cookie"] = data.get("douyin_cookie")   # 清理前旧 token 还在
        data["douyin_cookie"] = ""                              # 模拟真实清空效果
        data["douyin_ms_token"] = ""
    monkeypatch.setattr(auth, "_clear_platform", fake_clear)
    creds = auth.login("douyin")
    assert seen["platform"] == "douyin"
    assert seen["old_douyin_cookie"] == "old"  # 证明清理发生在 handler 运行之前
    assert creds.douyin_cookie == "fresh"      # 清理后 handler 的新 token 正常合入
    assert "weibo" in config.load_credentials().expired  # 其他平台失效标记保留


# ---------- 登录后有效性验证 ----------

def test_login_validation_failure_raises_and_marks_expired(env, monkeypatch):
    config.save_credentials(config.Credentials(zhihu_cookie=""))
    monkeypatch.setitem(auth.LOGIN_HANDLERS, "zhihu", lambda: {"zhihu_cookie": "bad"})
    monkeypatch.setitem(auth.VALIDATE_AFTER_LOGIN, "zhihu",
                        lambda patch: (False, "登录态已失效（HTTP 401）"))
    with pytest.raises(RuntimeError, match="登录态验证失败"):
        auth.login("zhihu")
    c = config.load_credentials()
    # 失效的 token 不保留，且标记 expired，UI 显示「登录过期」而非「未登录」
    assert c.zhihu_cookie == ""
    assert c.expired == {"zhihu": "登录态已失效（HTTP 401）"}
    assert auth.status()["zhihu"]["state"] == "expired"


def test_login_validation_network_error_passes(env, monkeypatch):
    # 验证器返回 None（网络故障）不判定失败，不因验证误伤登录流程
    config.save_credentials(config.Credentials(zhihu_cookie=""))
    monkeypatch.setitem(auth.LOGIN_HANDLERS, "zhihu", lambda: {"zhihu_cookie": "ok"})
    monkeypatch.setitem(auth.VALIDATE_AFTER_LOGIN, "zhihu", lambda patch: None)
    creds = auth.login("zhihu")
    assert creds.zhihu_cookie == "ok"
    assert auth.status()["zhihu"]["state"] == "ready"


# ---------- 探测函数（urlopen 打桩，离线） ----------

class _FakeResp:
    def __init__(self, status, body):
        self.status = status
        self._body = body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_zhihu_probe_valid(monkeypatch):
    monkeypatch.setattr(auth.urllib.request, "urlopen",
                        lambda req, timeout: _FakeResp(200, b'{"id": "abc123"}'))
    assert auth._zhihu_probe("z_c0=xx") == (True, "")


def test_zhihu_probe_401_expired(monkeypatch):
    from urllib.error import HTTPError
    monkeypatch.setattr(auth.urllib.request, "urlopen",
                        lambda req, timeout: (_ for _ in ()).throw(
                            HTTPError("https://www.zhihu.com", 401, "Unauthorized", {}, None)))
    ok, reason = auth._zhihu_probe("bad")
    assert ok is False and "HTTP 401" in reason


def test_zhihu_probe_network_error_none(monkeypatch):
    monkeypatch.setattr(auth.urllib.request, "urlopen",
                        lambda req, timeout: (_ for _ in ()).throw(TimeoutError("slow")))
    assert auth._zhihu_probe("bad") is None


def test_weibo_probe_visitor_system(monkeypatch):
    html = b"<html><title>Sina Visitor System</title></html>"
    monkeypatch.setattr(auth.urllib.request, "urlopen",
                        lambda req, timeout: _FakeResp(200, html))
    ok, reason = auth._weibo_probe("SUB=x")
    assert ok is False and "登录态" in reason
