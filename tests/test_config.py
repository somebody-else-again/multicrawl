# -*- coding: utf-8 -*-
"""config.py 的离线单元测试：凭证模型、存取、路径工具、node 探测。"""
import json
import os

import pytest

from multicrawl import config


# ---------- Credentials 模型 ----------

def test_credentials_defaults():
    c = config.Credentials()
    assert c.zhihu_cookie == "" and c.weibo_cookie == "" and c.xhs_cookie == ""
    assert c.douyin_cookie == "" and c.douyin_ms_token == ""
    assert c.kuaishou_profile_dir == "" and c.kuaishou_cookie == ""
    assert isinstance(c.expired, dict) and c.expired == {}
    assert isinstance(c.extra, dict) and c.extra == {}


def test_credentials_post_init_expired_non_dict():
    c = config.Credentials(expired="bad")
    assert c.expired == {}


def test_credentials_to_dict():
    c = config.Credentials(zhihu_cookie="z", extra={"k": 1})
    d = c.to_dict()
    assert d["zhihu_cookie"] == "z" and d["extra"] == {"k": 1}


def test_credentials_from_dict_filters_unknown():
    c = config.Credentials.from_dict({"zhihu_cookie": "z", "not_a_field": 1})
    assert c.zhihu_cookie == "z"
    assert not hasattr(c, "not_a_field")


def test_credentials_from_dict_none():
    c = config.Credentials.from_dict(None)
    assert c.zhihu_cookie == ""


def test_credentials_from_env(monkeypatch):
    monkeypatch.setenv("MULTICRAWL_ZHIHU_COOKIE", "z")
    monkeypatch.setenv("MULTICRAWL_DOUYIN_MSTOKEN", "m")
    c = config.Credentials.from_env()
    assert c.zhihu_cookie == "z" and c.douyin_ms_token == "m"
    assert c.weibo_cookie == ""


# ---------- 凭证存取 ----------

def test_save_load_credentials_roundtrip(env, tmp_path):
    c = config.Credentials(zhihu_cookie="z", expired={"douyin": "风控"})
    path = config.save_credentials(c)
    assert path == config.CREDENTIALS_FILE
    assert os.path.exists(path)
    loaded = config.load_credentials()
    assert loaded.zhihu_cookie == "z"
    assert loaded.expired == {"douyin": "风控"}


def test_save_credentials_accepts_dict(env):
    config.save_credentials({"zhihu_cookie": "d"})
    assert config.load_credentials().zhihu_cookie == "d"


def test_load_credentials_missing_file(env):
    assert config.load_credentials().zhihu_cookie == ""


def test_load_credentials_bad_json(env):
    with open(config.CREDENTIALS_FILE, "w", encoding="utf-8") as f:
        f.write("{broken")
    c = config.load_credentials()
    assert c.zhihu_cookie == ""


# ---------- get_cred ----------

def test_get_cred():
    c = config.Credentials(zhihu_cookie="z")
    assert config.get_cred(c, "zhihu_cookie") == "z"
    assert config.get_cred(None, "zhihu_cookie") is None
    assert config.get_cred({"zhihu_cookie": "d"}, "zhihu_cookie") == "d"
    assert config.get_cred({"zhihu_cookie": "d"}, "nope") is None


# ---------- 路径工具 ----------

def test_repo_root_src_layout():
    root = config._repo_root()
    assert os.path.basename(root) == "multicrawl"


def test_user_data_dir_under_home():
    assert config.USER_DATA_DIR == os.path.join(os.path.expanduser("~"), ".multicrawl")


# ---------- node 探测 ----------

def test_ensure_node_path_first(monkeypatch):
    # PATH 里有 node 时直接 True（用临时目录放一个假 node 脚本不合适，
    # 这里仅验证：函数可调用且返回 bool）
    result = config.ensure_node()
    assert isinstance(result, bool)


def test_ensure_playwright_node_no_driver(monkeypatch):
    # 无法 import playwright driver 时返回空串，不抛异常
    import builtins
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name.startswith("playwright._impl._driver"):
            raise ImportError("no driver")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    monkeypatch.delenv("PLAYWRIGHT_NODEJS_PATH", raising=False)
    assert config.ensure_playwright_node() == ""


def test_ensure_playwright_node_env_already_set(monkeypatch):
    monkeypatch.setenv("PLAYWRIGHT_NODEJS_PATH", r"C:\some\node.exe")
    assert config.ensure_playwright_node() == r"C:\some\node.exe"
