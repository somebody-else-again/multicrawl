# -*- coding: utf-8 -*-
"""shared fixtures：统一测试环境（临时用户目录 + 测试凭证对象）。"""
import os
import sys
import tempfile
import uuid

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

import pytest  # noqa: E402


@pytest.fixture()
def env(monkeypatch):
    """隔离测试：临时用户数据目录 + 空凭证对象（不触碰真实 ~/.multicrawl）。

    config.CREDENTIALS_FILE 是模块加载时算出的常量，必须与 USER_DATA_DIR
    一起 patch，否则 save/load_credentials 会读写真实凭证文件。
    """
    from multicrawl import config

    # 不用 tempfile.mkdtemp()：它在 Windows 上以 mode=0o700 建目录，Python 3.12 会把
    # 0o700 翻译成「仅 owner/SYSTEM/Administrators」的受保护 DACL 并丢弃继承 ACE，
    # 在低完整性沙箱（DSH workspace-write、AppContainer）里会导致目录建成后自己
    # 写不进文件（PermissionError）。改用普通 makedirs 继承父目录 ACL。
    tmp = os.path.join(tempfile.gettempdir(), f"mc_test_{uuid.uuid4().hex}")
    os.makedirs(tmp, exist_ok=True)
    monkeypatch.setattr(config, "USER_DATA_DIR", tmp)
    monkeypatch.setattr(config, "CREDENTIALS_FILE", os.path.join(tmp, "credentials.json"))
    monkeypatch.setattr(config, "BROWSER_PROFILE", os.path.join(tmp, "browser_profile"))
    monkeypatch.setattr(config, "DOUYIN_PROFILE", os.path.join(tmp, "douyin_profile"))
    monkeypatch.setattr(config, "KUAISHOU_PROFILE", os.path.join(tmp, "kuaishou_profile"))
    yield {"tmp": tmp, "credentials": config.Credentials()}


@pytest.fixture()
def tmp_path(request):
    """覆盖 pytest 内置 tmp_path：内置版本用 Path.mkdir(mode=0o700) 建目录，在 Windows
    低完整性沙箱里会丢弃继承 ACE 导致写不进文件（与 env 夹具同根因）。这里用普通
    makedirs 建一个每测试独立的目录，语义与内置 tmp_path 一致（返回 pathlib.Path）。
    """
    from pathlib import Path

    d = Path(tempfile.gettempdir()) / f"mc_tmp_{uuid.uuid4().hex}"
    d.mkdir(parents=True, exist_ok=True)
    request.addfinalizer(lambda: _rmtree(d))
    return d


def _rmtree(path):
    import shutil
    try:
        shutil.rmtree(path, ignore_errors=True)
    except Exception:
        pass
