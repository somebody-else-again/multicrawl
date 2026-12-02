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
    os.makedirs(d)
    config.save_credentials(config.Credentials(kuaishou_profile_dir=d))
    assert auth.status()["kuaishou"]["state"] == "ready"
    config.save_credentials(config.Credentials(kuaishou_profile_dir=os.path.join(env["tmp"], "nope")))
    assert auth.status()["kuaishou"]["state"] == "need_login"


def test_login_clears_expired_flag(env, monkeypatch):
    # 模拟 handler 返回 patch，验证 login() 合并 + 清 expired 逻辑
    config.save_credentials(config.Credentials(zhihu_cookie="", expired={"zhihu": "过期"}))
    monkeypatch.setitem(auth.LOGIN_HANDLERS, "zhihu", lambda: {"zhihu_cookie": "new"})
    creds = auth.login("zhihu")
    assert creds.zhihu_cookie == "new"
    assert "zhihu" not in creds.expired
    assert auth.status()["zhihu"]["state"] == "ready"
