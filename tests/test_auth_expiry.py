# -*- coding: utf-8 -*-
"""登录态过期自动清理：mark_expired / status 三态。"""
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
