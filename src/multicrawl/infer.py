# -*- coding: utf-8 -*-
"""通用字段推断：内容形式 / 时长档 / 互动热度档（与主题无关）。"""


def infer_content_type(platform, duration_sec=0):
    if platform == "bilibili":
        return "横屏中长视频" if (duration_sec or 0) > 60 else "竖屏短视频"
    if platform in ("douyin", "kuaishou"):
        return "竖屏短视频"
    if platform == "xiaohongshu":
        return "图文笔记"
    if platform == "zhihu":
        return "专栏文章"
    if platform == "weibo":
        return "微博帖子"
    if platform == "wechat":
        return "公众号文章"
    return "其他"


def infer_duration_bucket(platform, duration_sec):
    if platform in ("xiaohongshu", "zhihu", "weibo", "wechat"):
        return "图文/文章"
    if not duration_sec or duration_sec <= 0:
        return "未知"
    if duration_sec < 60:
        return "<1分钟"
    if duration_sec < 180:
        return "1-3分钟"
    if duration_sec < 600:
        return "3-10分钟"
    if duration_sec < 1800:
        return "10-30分钟"
    return ">30分钟"


def infer_engagement(like_count):
    like = like_count or 0
    if like >= 100000:
        return "现象级"
    if like >= 10000:
        return "爆款"
    if like >= 1000:
        return "热门"
    if like >= 100:
        return "一般"
    return "冷门"


def enrich(rec):
    """给一条基础记录补充 content_type / duration_bucket / engagement_level。"""
    rec = dict(rec)
    platform = rec.get("platform", "")
    duration = rec.get("duration_sec", 0)
    if not rec.get("content_type"):
        rec["content_type"] = infer_content_type(platform, duration)
    if not rec.get("duration_bucket"):
        rec["duration_bucket"] = infer_duration_bucket(platform, duration)
    rec["engagement_level"] = infer_engagement(rec.get("like_count", 0))
    return rec
