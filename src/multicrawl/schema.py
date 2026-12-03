# -*- coding: utf-8 -*-
"""统一 18 列数据结构与标准化工具。

输出为平台无关的通用字段，适用于任意主题的多平台内容采集。
"""

# 输出列顺序（通用字段，与主题无关）
COLUMNS = [
    "platform", "title", "author", "publish_time", "content_type",
    "duration_bucket", "engagement_level",
    "play_count", "like_count", "comment_count", "share_count",
    "coin_count", "favorite_count", "danmaku_count", "duration_sec",
    "data_source", "keyword", "url",
]

# 平台采集层负责填写的「基础字段」；其余 3 列由 infer.enrich() 补全
BASE_FIELDS = [
    "platform", "title", "author", "publish_time", "duration_sec",
    "play_count", "like_count", "comment_count", "share_count",
    "coin_count", "favorite_count", "danmaku_count", "url",
    "keyword", "data_source",
]

# 数值列（统一转 int，缺失保留 None）
NUM_COLS = ["play_count", "like_count", "comment_count", "share_count",
            "coin_count", "favorite_count", "danmaku_count", "duration_sec"]


def clean_text(s):
    """清洗孤立 surrogate（平台接口偶尔返回截断 emoji 如 \\udcaf）。

    这种字符串无法用 UTF-8 编码（JSON 输出/写文件都会炸）；只对坏字符串
    做清洗，正常字符串原样返回。
    """
    if not isinstance(s, str):
        return s
    try:
        s.encode("utf-8")
        return s
    except UnicodeEncodeError:
        return s.encode("utf-8", "ignore").decode("utf-8", "ignore")


def normalize_record(rec, platform, keyword):
    """把平台返回的原始 dict 裁剪/补齐为 BASE_FIELDS，数值列转 int。

    平台解析器可能因条目缺字段返回 None；这里直接跳过（返回 None），
    由调用方过滤，避免整批搜索因一条脏数据炸掉。
    """
    if not isinstance(rec, dict):
        return None
    out = {}
    for f in BASE_FIELDS:
        out[f] = rec.get(f)
    out["platform"] = rec.get("platform") or platform
    out["keyword"] = rec.get("keyword") or keyword
    out["data_source"] = rec.get("data_source") or "real"
    for f in ("title", "author", "url", "keyword", "publish_time"):
        out[f] = clean_text(out.get(f))
    for c in NUM_COLS:
        v = out.get(c)
        if v is None or v == "":
            out[c] = None
        else:
            try:
                out[c] = int(v)
            except (TypeError, ValueError):
                out[c] = None
    return out


def dedup(records, key="url"):
    """按 url 去重（保序），url 缺失的记录保留。"""
    seen, out = set(), []
    for r in records:
        k = r.get(key)
        if k and k in seen:
            continue
        if k:
            seen.add(k)
        out.append(r)
    return out
