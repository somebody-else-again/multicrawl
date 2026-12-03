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
    # 盘符冒号 / 任意点号 / 绝对路径也拦（batch_id 本身只应是 YYYYmmdd_HHMMSS_hex4）
    assert history.load_batch("C:evil") is None
    assert history.load_batch("a.b") is None
    assert history.load_batch("/etc/passwd") is None


def test_record_history_strips_lone_surrogate(env):
    """含孤立 surrogate 的记录要能落盘并回读（修复前 ensure_ascii 回退仍炸）。"""
    rec = _sample_record()
    rec["title"] = "ab\udcafcd"
    bid = history.record_history("kw", ["test"], 1, None, [rec], {"test": {"ok": True, "count": 1, "error": ""}})
    batch = history.load_batch(bid)
    assert batch is not None
    assert batch["records"][0]["title"] == "abcd"


def test_export_batch_csv_xlsx(env, monkeypatch):
    """export_batch 走 default_save_path（默认落 ~/Documents，沙箱不可写），把 ~
    重定向到测试目录后再验证。"""
    import multicrawl
    monkeypatch.setattr(multicrawl.os.path, "expanduser",
                        lambda p: env["tmp"] if p == "~" else os.path.join(env["tmp"], p[2:]))
    records = [_sample_record(), _sample_record("https://example.com/v/2")]
    bid = history.record_history("测试词", ["test"], 2, None, records,
                                 {"test": {"ok": True, "count": 2, "error": ""}})
    paths = history.export_batch(bid, ["csv", "xlsx"])
    assert len(paths) == 2
    for p in paths:
        assert os.path.exists(p)
        assert "测试词" in p
    with open(paths[0], encoding="utf-8-sig") as f:
        text = f.read()
    assert text.splitlines()[0].startswith("platform")
    assert len(text.splitlines()) == 3
    assert any(ch.isdigit() for ch in os.path.basename(paths[0]))


def test_default_save_path_ts(env, monkeypatch):
    from multicrawl import default_save_path
    import multicrawl
    monkeypatch.setattr(multicrawl.os.path, "expanduser",
                        lambda p: env["tmp"] if p == "~" else os.path.join(env["tmp"], p[2:]))
    p = default_save_path("AI 关键词", "csv", ts="20261202_130000")
    assert p.endswith("AI_关键词_20261202_130000.csv")
    recs = [_sample_record()]
    saved = save_records(recs, p)
    assert saved == p and os.path.exists(saved)


def test_export_unknown_batch_raises(env):
    import pytest
    with pytest.raises(ValueError):
        history.export_batch("no_such_batch", ["csv"])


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


def test_delete_batch_removes_history_keeps_exported_files(env, monkeypatch):
    """delete_batch 只删批次文件+索引行，不碰已导出的 csv/xlsx。"""
    import multicrawl
    monkeypatch.setattr(multicrawl.os.path, "expanduser",
                        lambda p: env["tmp"] if p == "~" else os.path.join(env["tmp"], p[2:]))
    # 准备两条历史 + 一个导出文件
    bid1 = history.record_history("待删", ["test"], 1, None, [_sample_record()],
                                  {"test": {"ok": True, "count": 1, "error": ""}})
    bid2 = history.record_history("保留", ["test"], 1, None, [_sample_record("https://example.com/v/2")],
                                  {"test": {"ok": True, "count": 1, "error": ""}})
    saved = history.export_batch(bid1, ["csv"])
    exported = saved[0]
    assert os.path.exists(exported)
    entry = next(e for e in history.list_history(20) if e["batch_id"] == bid1)
    assert os.path.exists(entry["batch_file"])

    # 删除 bid1
    assert history.delete_batch(bid1) is True
    remaining = history.list_history(20)
    assert [e["batch_id"] for e in remaining] == [bid2]  # bid1 从索引消失，bid2 保留
    assert history.load_batch(bid1) is None
    assert os.path.exists(exported)  # 导出文件仍在
    assert history.delete_batch(bid1) is False  # 再删返回 False

    # bid2 不受影响
    assert history.load_batch(bid2) is not None


def test_delete_batch_rejects_traversal(env):
    # 非法 id 不能删任何东西
    assert history.delete_batch("../evil") is False
    assert history.delete_batch("..") is False
    assert history.delete_batch("C:evil") is False
    assert history.delete_batch("") is False
    assert history.delete_batch("no_such_batch") is False


def test_delete_all_history(env, monkeypatch):
    import multicrawl
    monkeypatch.setattr(multicrawl.os.path, "expanduser",
                        lambda p: env["tmp"] if p == "~" else os.path.join(env["tmp"], p[2:]))
    # 空历史
    assert history.delete_all_history() == 0
    # 造 3 条 + 导出文件
    bids = []
    for i in range(3):
        bids.append(history.record_history("kw" + str(i), ["test"], 1, None,
                                          [_sample_record("https://example.com/v/" + str(i))],
                                          {"test": {"ok": True, "count": 1, "error": ""}}))
    saved = history.export_batch(bids[0], ["csv"])
    exported = saved[0]
    assert history.delete_all_history() == 3
    assert history.list_history(50) == []
    assert all(history.load_batch(b) is None for b in bids)
    assert os.path.exists(exported)  # 导出文件仍保留
    assert history.delete_all_history() == 0
