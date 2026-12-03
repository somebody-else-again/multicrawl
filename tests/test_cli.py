# -*- coding: utf-8 -*-
"""CLI JSON 协议：handle() 纯逻辑（不进 main 循环、不真实采集）。"""
import pytest

from multicrawl import cli
from multicrawl import config


def test_list_platforms_command():
    resp = cli.handle({"command": "list-platforms"})
    assert resp["ok"] is True
    assert set(resp["platforms"]) == {"bilibili", "zhihu", "weibo",
                                      "douyin", "xiaohongshu", "kuaishou"}
    # methods 为全量映射（platform -> 方式列表）
    assert set(resp["methods"]) == set(resp["platforms"])
    assert resp["methods"]["bilibili"][0]["id"] == "api"


def test_health_all_deps_missing(monkeypatch):
    # 模拟全部依赖缺失：返回 missing 且不启动浏览器
    import builtins
    real_import = builtins.__import__

    def fake_import(name, *a, **kw):
        if name in ("playwright", "curl_cffi", "httpx", "openpyxl"):
            raise ImportError(f"simulated missing {name}")
        return real_import(name, *a, **kw)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    resp = cli.handle({"command": "health"})
    assert resp["ok"] is True
    h = resp["health"]
    assert h["playwright"] == "missing"
    assert h["curl_cffi"] == "missing"
    assert h["httpx"] == "missing"
    assert h["openpyxl"] == "missing"
    assert "python" in h
    assert "playwright_browser" not in h  # playwright 缺失时不探测浏览器


def test_status_command(env):
    config.save_credentials(config.Credentials(zhihu_cookie="z"))
    resp = cli.handle({"command": "status"})
    assert resp["ok"] is True
    assert resp["status"]["zhihu"]["state"] == "ready"


def test_delete_history_command(env):
    from multicrawl import history
    bid = history.record_history("kw", ["test"], 1, None,
                                 [{"platform": "test", "title": "t", "url": "https://e.com/1"}],
                                 {"test": {"ok": True, "count": 1, "error": ""}})
    resp = cli.handle({"command": "delete-history", "batch_id": bid})
    assert resp["ok"] is True and resp["deleted"] == bid
    assert "文件保留" in resp["note"]
    assert history.load_batch(bid) is None
    # 缺参数 / 不存在的批次
    assert cli.handle({"command": "delete-history"})["ok"] is False
    assert cli.handle({"command": "delete-history", "batch_id": "no_such"})["ok"] is False


def test_delete_all_history_command(env):
    from multicrawl import history
    for i in range(2):
        history.record_history("kw", ["test"], 1, None,
                               [{"platform": "test", "title": "t", "url": "https://e.com/" + str(i)}],
                               {"test": {"ok": True, "count": 1, "error": ""}})
    resp = cli.handle({"command": "delete-all-history"})
    assert resp["ok"] is True and resp["deleted"] == 2
    assert "导出" in resp["note"]
    assert history.list_history(50) == []
    # 再调一次返回 0
    assert cli.handle({"command": "delete-all-history"})["deleted"] == 0


def test_search_missing_platform():
    resp = cli.handle({"command": "search", "keyword": "AI"})
    assert resp["ok"] is False and "platform" in resp["error"]


def test_search_missing_keyword():
    resp = cli.handle({"command": "search", "platform": "bilibili"})
    assert resp["ok"] is False and "keyword" in resp["error"]
    resp2 = cli.handle({"command": "search", "platform": "bilibili", "keyword": "   "})
    assert resp2["ok"] is False


def test_search_bad_count_falls_back_to_20(monkeypatch):
    calls = {}

    def fake_search_report(keyword, count, **kw):
        calls["count"] = count
        return [], {}, "batch"

    monkeypatch.setattr(cli, "search_report", fake_search_report)
    for bad in ("abc", None, "", 0, "5.5"):
        calls.clear()
        resp = cli.handle({"command": "search", "platform": "bilibili",
                           "keyword": "AI", "count": bad})
        assert resp["ok"] is True
        assert calls["count"] == 20


def test_search_all_targets_and_batch(monkeypatch):
    def fake_search_report(keyword, count, **kw):
        assert kw.get("method") is None  # 未指定方式
        return [{"title": "t"}], {"bilibili": {"ok": True, "count": 1}}, "batch123"

    monkeypatch.setattr(cli, "search_report", fake_search_report)
    resp = cli.handle({"command": "search", "platform": "all", "keyword": "AI", "count": 5})
    assert resp["ok"] is True
    assert resp["batch_id"] == "batch123"
    assert len(resp["targets"]) == 6  # platform=all → 全部平台
    assert resp["saved"] is None  # 未给保存参数


def test_search_save_path_and_formats(monkeypatch):
    saved_calls = []

    def fake_search_report(keyword, count, **kw):
        return [{"title": "t"}], {}, "b1"

    def fake_save_records(records, path):
        saved_calls.append(("save_records", path))
        return path

    def fake_default_save_path(keyword, ext):
        return f"C:/out/{keyword}.{ext}"

    monkeypatch.setattr(cli, "search_report", fake_search_report)
    monkeypatch.setattr(cli, "save_records", fake_save_records)
    monkeypatch.setattr(cli, "default_save_path", fake_default_save_path)
    resp = cli.handle({"command": "search", "platform": "bilibili", "keyword": "AI",
                       "save_path": "C:/out/manual.csv",
                       "save_formats": ["csv", "xlsx", "json"]})
    # save_path 先保存；save_formats 里只有 csv/xlsx 生效，json 被跳过
    assert resp["saved"] == ["C:/out/manual.csv", "C:/out/AI.csv", "C:/out/AI.xlsx"]
    assert len(saved_calls) == 3


def test_history_bad_limit_falls_back_to_50(monkeypatch):
    captured = {}

    def fake_list_history(limit):
        captured["limit"] = limit
        return []

    monkeypatch.setattr(cli, "list_history", fake_list_history)
    resp = cli.handle({"command": "history", "limit": "abc"})
    assert resp["ok"] is True and captured["limit"] == 50


def test_history_detail_missing_batch(monkeypatch):
    monkeypatch.setattr(cli, "load_batch", lambda bid: None)
    resp = cli.handle({"command": "history-detail", "batch_id": "nope"})
    assert resp["ok"] is False and "找不到" in resp["error"]


def test_save_unknown_batch_error(monkeypatch):
    def boom(bid, formats):
        raise ValueError("找不到批次 'nope'")

    monkeypatch.setattr(cli, "export_batch", boom)
    resp = cli.handle({"command": "save", "batch_id": "nope", "formats": ["csv"]})
    assert resp["ok"] is False and "找不到" in resp["error"]


def test_unknown_command():
    resp = cli.handle({"command": "no-such-command"})
    assert resp["ok"] is False and "未知命令" in resp["error"]
