# -*- coding: utf-8 -*-
"""infer 推断：content_type / duration_bucket / engagement / enrich。"""
from multicrawl.infer import (infer_content_type, infer_duration_bucket,
                              infer_engagement, enrich)


def test_content_type_bilibili_boundaries():
    # 60 秒以内算短视频；None 不抛异常按 0 处理
    assert infer_content_type("bilibili", None) == "竖屏短视频"
    assert infer_content_type("bilibili", 0) == "竖屏短视频"
    assert infer_content_type("bilibili", 60) == "竖屏短视频"
    assert infer_content_type("bilibili", 61) == "横屏中长视频"


def test_content_type_short_video_platforms():
    # 抖音/快手恒为竖屏短视频（与时长无关）
    assert infer_content_type("douyin", 30) == "竖屏短视频"
    assert infer_content_type("kuaishou", 120) == "竖屏短视频"


def test_content_type_text_platforms():
    assert infer_content_type("xiaohongshu") == "图文笔记"
    assert infer_content_type("zhihu") == "专栏文章"
    assert infer_content_type("weibo") == "微博帖子"
    assert infer_content_type("wechat") == "公众号文章"
    assert infer_content_type("unknown-platform") == "其他"


def test_duration_bucket_text_platforms():
    # 图文平台不按时长分档
    for p in ("xiaohongshu", "zhihu", "weibo", "wechat"):
        assert infer_duration_bucket(p, 100) == "图文/文章"


def test_duration_bucket_boundaries():
    assert infer_duration_bucket("bilibili", None) == "未知"
    assert infer_duration_bucket("bilibili", 0) == "未知"
    assert infer_duration_bucket("bilibili", 59) == "<1分钟"
    assert infer_duration_bucket("bilibili", 60) == "1-3分钟"
    assert infer_duration_bucket("bilibili", 179) == "1-3分钟"
    assert infer_duration_bucket("bilibili", 180) == "3-10分钟"
    assert infer_duration_bucket("bilibili", 599) == "3-10分钟"
    assert infer_duration_bucket("bilibili", 600) == "10-30分钟"
    assert infer_duration_bucket("bilibili", 1800) == ">30分钟"


def test_engagement_boundaries():
    assert infer_engagement(100000) == "现象级"
    assert infer_engagement(99999) == "爆款"
    assert infer_engagement(10000) == "爆款"
    assert infer_engagement(9999) == "热门"
    assert infer_engagement(1000) == "热门"
    assert infer_engagement(100) == "一般"
    assert infer_engagement(99) == "冷门"
    assert infer_engagement(None) == "冷门"


def test_enrich_fills_missing_fields():
    src = {"platform": "bilibili", "duration_sec": 120}
    rec = enrich(src)
    assert rec["content_type"] == "横屏中长视频"
    assert rec["duration_bucket"] == "1-3分钟"
    assert rec["engagement_level"] == "冷门"
    # 输入 dict 不被原地修改（enrich 返回新 dict）
    assert "content_type" not in src


def test_enrich_keeps_existing_content_fields():
    rec = enrich({"platform": "bilibili", "duration_sec": 120,
                  "content_type": "自定义类型", "duration_bucket": "自定义档"})
    assert rec["content_type"] == "自定义类型"
    assert rec["duration_bucket"] == "自定义档"


def test_enrich_engagement_always_recomputed():
    # engagement_level 总是按 like_count 重算，不保留旧值
    rec = enrich({"platform": "bilibili", "like_count": 5000,
                  "engagement_level": "冷门"})
    assert rec["engagement_level"] == "热门"
