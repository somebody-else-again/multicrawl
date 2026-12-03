# -*- coding: utf-8 -*-
"""统一 18 列 schema：标准化与去重。"""
from multicrawl import schema


def _raw(overrides=None):
    r = {
        "platform": "test",
        "title": "标题",
        "author": "作者",
        "publish_time": "2026-01-01 00:00:00",
        "duration_sec": "75",
        "play_count": "100",
        "like_count": "50",
        "comment_count": "12",
        "share_count": "",
        "coin_count": None,
        "favorite_count": "8",
        "danmaku_count": "3",
        "url": "https://example.com/a",
        "keyword": "kw",
        "data_source": "real",
    }
    r.update(overrides or {})
    return r


def test_columns_order_and_count():
    assert len(schema.COLUMNS) == 18
    assert schema.COLUMNS[0] == "platform"
    assert "publish_time" in schema.COLUMNS
    assert "url" in schema.COLUMNS


def test_normalize_fills_platform_and_keyword():
    out = schema.normalize_record({"title": "t", "url": "u"}, "bilibili", "AI")
    assert out["platform"] == "bilibili"
    assert out["keyword"] == "AI"
    assert out["data_source"] == "real"


def test_normalize_converts_numbers_and_blank_to_none():
    out = schema.normalize_record(_raw(), "test", "kw")
    assert out["duration_sec"] == 75
    assert out["play_count"] == 100
    assert out["share_count"] is None  # 空字符串 → None
    assert out["coin_count"] is None


def test_normalize_bad_number_becomes_none():
    out = schema.normalize_record(_raw({"like_count": "not-a-number"}), "test", "kw")
    assert out["like_count"] is None


def test_normalize_non_dict_returns_none():
    """平台解析器对缺字段条目返回 None 时，normalize_record 不能炸（返回 None 由调用方过滤）。"""
    assert schema.normalize_record(None, "test", "kw") is None
    assert schema.normalize_record("not-a-dict", "test", "kw") is None


def test_normalize_strips_lone_surrogates():
    out = schema.normalize_record(_raw({"title": "ab\udcafcd"}), "test", "kw")
    assert out["title"] == "abcd"


def test_dedup_by_url_keeps_order():
    recs = [{"url": "u1", "title": "a"}, {"url": "u2", "title": "b"},
            {"url": "u1", "title": "a-dup"}, {"url": "u3", "title": "c"}]
    out = schema.dedup(recs)
    assert [r["title"] for r in out] == ["a", "b", "c"]


def test_dedup_keeps_missing_url():
    recs = [{"url": "", "title": "x"}, {"url": None, "title": "y"}, {"url": "u", "title": "z"}]
    out = schema.dedup(recs)
    assert [r["title"] for r in out] == ["x", "y", "z"]
