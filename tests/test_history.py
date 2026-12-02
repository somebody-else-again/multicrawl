# -*- coding: utf-8 -*-
"""搜索历史：批次文件 + 索引 + 事后导出。"""
import json
import os

from multicrawl import history, save_records


def _sample_record(url="https://example.com/v/1"):
    return {
        "platform": "test", "title": "标题", "author": "作者",
        "publish_time": "2026-01-01 00:00:00", "content_type": "文章",
        "duration_bucket": "", "engagement_level": "中",
        "play_count": 100, "like_count": 50, "comment_count": 12,
        "share_count": None, "coin_count": None, "favorite_count": 8,
        "danmaku_count": 3, "duration_sec": 75,
        "data_source": "real", "keyword": "kw", "url": url,
    }


def test_history_roundtrip(env):
    records = [_sample_record(), _sample_record("https://example.com/v/2")]
    report = {"test": {"ok": True, "count": 2, "error": ""}}
    bid = history.record_history("kw", ["test"], 2, None, records, report)
    assert bid

    # 索引：最新在前，含摘要字段
    entries = history.list_history(20)
    assert len(entries) == 1
    assert entries[0]["batch_id"] == bid
    assert entries[0]["keyword"] == "kw"
    assert entries[0]["total"] == 2
    assert entries[0]["ok_platforms"] == 1

    # 批次：含全量记录与报告
    batch = history.load_batch(bid)
    assert batch is not None
    assert batch["batch_id"] == bid
    assert batch["report"] == report
    assert len(batch["records"]) == 2

    # 索引文件与批次文件都在隔离目录内
    assert entries[0]["batch_file"].startswith(env["tmp"])
    assert os.path.exists(entries[0]["batch_file"])


def test_list_history_limits_and_latest_first(env):
    for i in range(3):
        history.record_history(f"kw{i}", ["test"], 1, None, [_sample_record()],
                               {"test": {"ok": True, "count": 1, "error": ""}})
    all_entries = history.list_history(50)
    assert len(all_entries) == 3
    assert all_entries[0]["keyword"] == "kw2"  # 最新在前
    assert len(history.list_history(2)) == 2


def test_load_batch_rejects_traversal():
    assert history.load_batch("../evil") is None
    assert history.load_batch("..") is None
    assert history.load_batch("") is None
    assert history.load_batch("no_such_batch_1234") is None


def test_export_batch_csv_xlsx(env):
    records = [_sample_record(), _sample_record("https://example.com/v/2")]
    bid = history.record_history("测试词", ["test"], 2, None, records,
                                 {"test": {"ok": True, "count": 2, "error": ""}})
    paths = history.export_batch(bid, ["csv", "xlsx"])
    assert len(paths) == 2
    for p in paths:
        assert os.path.exists(p)
        assert "测试词" in p
    # csv 内容含表头与两行数据（utf-8-sig 带 BOM）
    with open(paths[0], encoding="utf-8-sig") as f:
        text = f.read()
    assert text.splitlines()[0].startswith("platform")
    assert len(text.splitlines()) == 3
    # 导出路径与批次时间戳相关（文件名含 14 位时间戳）
    assert any(ch.isdigit() for ch in os.path.basename(paths[0]))


def test_export_unknown_batch_raises(env):
    import pytest
    with pytest.raises(ValueError):
        history.export_batch("no_such_batch", ["csv"])


def test_default_save_path_ts():
    from multicrawl import default_save_path
    p = default_save_path("AI 关键词", "csv", ts="20261202_130000")
    assert p.endswith("AI_关键词_20261202_130000.csv")
    # save_records 与路径往返
    recs = [_sample_record()]
    saved = save_records(recs, p)
    assert saved == p and os.path.exists(saved)


def test_index_survives_bad_lines(env):
    # 索引里混入损坏行不应影响其他条目
    idx = os.path.join(env["tmp"], "history.jsonl")
    with open(idx, "w", encoding="utf-8") as f:
        f.write("not-json\n")
    history.record_history("kw", ["test"], 1, None, [_sample_record()],
                           {"test": {"ok": True, "count": 1, "error": ""}})
    entries = history.list_history(20)
    assert len(entries) == 1
    assert entries[0]["keyword"] == "kw"


def test_history_records_failed_report(env):
    # 失败报告也写历史：ok_platforms=0，批次文件含失败原因
    bid = history.record_history(
        "kw", ["test"], 3, None, [],
        {"test": {"ok": False, "count": 0, "error": "模拟失败"}})
    entries = history.list_history(20)
    assert entries[0]["batch_id"] == bid
    assert entries[0]["total"] == 0
    assert entries[0]["ok_platforms"] == 0
    batch = history.load_batch(bid)
    assert batch["report"]["test"]["ok"] is False
    assert batch["report"]["test"]["error"] == "模拟失败"


def test_export_batch_bad_format_raises(env):
    import pytest
    bid = history.record_history("kw", ["test"], 1, None, [_sample_record()],
                                 {"test": {"ok": True, "count": 1, "error": ""}})
    with pytest.raises(ValueError):
        history.export_batch(bid, ["json"])


def test_list_history_empty_dir(env):
    # 从未写过历史 → 空列表（不抛异常）
    assert history.list_history(50) == []
