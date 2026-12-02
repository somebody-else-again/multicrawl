# -*- coding: utf-8 -*-
"""MediaCrawler 候选方式的离线单元测试（不触发 subprocess 真实调用）。"""
import json

import pytest

from multicrawl import mediacrawler as mc


def test_platform_map():
    assert mc.MC_PLATFORM_MAP == {
        "bilibili": "bili", "douyin": "dy", "kuaishou": "ks",
        "weibo": "wb", "xiaohongshu": "xhs", "zhihu": "zhihu",
    }


def test_flatten_nested_dict():
    flat = mc._flatten({"a": {"b": 1, "c": {"d": 2}}, "e": 3})
    assert flat == {"a.b": 1, "a.c.d": 2, "e": 3}


def test_flatten_list_capped():
    flat = mc._flatten({"items": [{"x": i} for i in range(15)]})
    assert "items[0].x" in flat
    assert "items[9].x" in flat
    assert "items[10].x" not in flat


def test_flatten_non_dict():
    assert mc._flatten("str") == {}
    assert mc._flatten(5) == {}


def test_get_exact_then_suffix():
    flat = {"title": "t", "user.name": "n", "x.like_count": 9, "like_count": ""}
    assert mc._get(flat, ["title"]) == "t"
    assert mc._get(flat, ["nickname", "user.name"]) == "n"
    # 精确命中但为空 → 落到后缀匹配
    assert mc._get(flat, ["like_count"]) == 9
    assert mc._get(flat, ["not_exist"]) is None


def test_to_record():
    rec = mc._to_record("douyin", {
        "title": "  短 视频 " * 100,
        "nickname": "作者A",
        "like_count": "12",
        "comment_count": 3,
        "share_count": None,
        "view_count": 456,
        "url": "https://example.com/v/1",
    })
    assert rec["platform"] == "douyin"
    assert len(rec["title"]) == 200  # 截断
    assert rec["author"] == "作者A"
    assert rec["like_count"] == 12  # 字符串数字统一转 int
    assert rec["comment_count"] == 3
    assert rec["play_count"] == 456
    assert rec["url"] == "https://example.com/v/1"
    assert rec["coin_count"] is None and rec["danmaku_count"] is None
    assert rec["data_source"] == "real"


def test_to_record_empty_title():
    rec = mc._to_record("weibo", {"author": "x"})
    assert rec["title"] == "" and rec["author"] == "x"


def test_search_unknown_platform():
    with pytest.raises(ValueError):
        mc.search("nonexistent", "kw")


def test_search_missing_dir(monkeypatch, tmp_path):
    from multicrawl import config
    monkeypatch.setattr(config, "MEDIACRAWLER_DIR", str(tmp_path / "no-such-dir"))
    with pytest.raises(RuntimeError):
        mc.search("bilibili", "kw")


def test_read_output_no_files(monkeypatch, tmp_path):
    from multicrawl import config
    monkeypatch.setattr(config, "MEDIACRAWLER_DIR", str(tmp_path))
    with pytest.raises(RuntimeError):
        mc._read_output("bilibili", "bili", 5)


def test_read_output_dict_wrapped(monkeypatch, tmp_path):
    from multicrawl import config
    d = tmp_path / "data" / "bili"
    d.mkdir(parents=True)
    item = {"title": "标题", "author": "作者"}
    (d / "search_20261202.json").write_text(json.dumps(item), encoding="utf-8")
    monkeypatch.setattr(config, "MEDIACRAWLER_DIR", str(tmp_path))
    records = mc._read_output("bilibili", "bili", 5)
    assert len(records) == 1
    assert records[0]["title"] == "标题"


def test_read_output_corrupt_json(monkeypatch, tmp_path):
    from multicrawl import config
    d = tmp_path / "data" / "bili"
    d.mkdir(parents=True)
    (d / "search_bad.json").write_text("{broken", encoding="utf-8")
    monkeypatch.setattr(config, "MEDIACRAWLER_DIR", str(tmp_path))
    assert mc._read_output("bilibili", "bili", 5) == []


def test_read_output_count_cap(monkeypatch, tmp_path):
    from multicrawl import config
    d = tmp_path / "data" / "zhihu"
    d.mkdir(parents=True)
    (d / "search_many.json").write_text(
        json.dumps([{"title": f"t{i}"} for i in range(30)]), encoding="utf-8")
    monkeypatch.setattr(config, "MEDIACRAWLER_DIR", str(tmp_path))
    records = mc._read_output("zhihu", "zhihu", 10)
    assert len(records) == 10
