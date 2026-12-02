# -*- coding: utf-8 -*-
"""shared fixtures：统一测试环境（临时用户目录 + 测试凭证对象）。"""
import os
import sys
import tempfile

sys.path.insert(0, r"C:\code\multicrawl\src")

import pytest  # noqa: E402


@pytest.fixture()
def env(monkeypatch):
    """隔离测试：临时用户数据目录 + 空凭证对象（不触碰真实 ~/.multicrawl）。

    config.CREDENTIALS_FILE 是模块加载时算出的常量，必须与 USER_DATA_DIR
    一起 patch，否则 save/load_credentials 会读写真实凭证文件。
    """
    from multicrawl import config

    tmp = tempfile.mkdtemp(prefix="mc_test_")
    monkeypatch.setattr(config, "USER_DATA_DIR", tmp)
    monkeypatch.setattr(config, "CREDENTIALS_FILE", os.path.join(tmp, "credentials.json"))
    monkeypatch.setattr(config, "BROWSER_PROFILE", os.path.join(tmp, "browser_profile"))
    monkeypatch.setattr(config, "DOUYIN_PROFILE", os.path.join(tmp, "douyin_profile"))
    monkeypatch.setattr(config, "KUAISHOU_PROFILE", os.path.join(tmp, "kuaishou_profile"))
    yield {"tmp": tmp, "credentials": config.Credentials()}
