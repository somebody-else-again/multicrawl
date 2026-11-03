# -*- coding: utf-8 -*-
"""平台采集器注册表（单平台 import 失败不连锁爆炸）。"""
import importlib

from ..config import log

_SPECS = [
    ("bilibili", "bilibili", "BilibiliScraper"),
    ("zhihu", "zhihu", "ZhihuScraper"),
    ("weibo", "weibo", "WeiboScraper"),
    ("douyin", "douyin", "DouyinScraper"),
    ("xiaohongshu", "xiaohongshu", "XiaohongshuScraper"),
    ("kuaishou", "kuaishou", "KuaishouScraper"),
]

REGISTRY = {}
for _key, _mod, _cls in _SPECS:
    try:
        _m = importlib.import_module(f"{__package__}.{_mod}")
        REGISTRY[_key] = getattr(_m, _cls)
    except Exception as _e:  # noqa: BLE001
        log(f"[platforms] {_key} 不可用: {_e}")
