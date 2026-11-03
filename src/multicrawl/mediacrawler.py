# -*- coding: utf-8 -*-
"""MediaCrawler 候选项：subprocess 调用 MediaCrawler 搜索，读取 JSON 输出并转换为通用记录。

MediaCrawler 是第三方开源框架（https://github.com/NanmiCoder/MediaCrawler），
覆盖 bilibili/douyin/kuaishou/weibo/xiaohongshu/zhihu 等平台，用 Playwright 浏览器爬取。
这里作为「候选项」：当各平台签名直连方式失效时，可切到 MediaCrawler。
"""
import glob
import json
import os
import subprocess
import sys

from . import config

# multicrawl 平台 id -> MediaCrawler 平台 id
MC_PLATFORM_MAP = {
    "bilibili": "bili",
    "douyin": "dy",
    "kuaishou": "ks",
    "weibo": "wb",
    "xiaohongshu": "xhs",
    "zhihu": "zhihu",
}


def _flatten(d, prefix=""):
    """把嵌套 dict 扁平化为 ``key.subkey`` 形式（列表最多展开前 10 项，防数据膨胀）。"""
    out = {}
    if isinstance(d, dict):
        for k, v in d.items():
            if isinstance(v, dict):
                out.update(_flatten(v, prefix + k + "."))
            elif isinstance(v, list):
                for i, x in enumerate(v[:10]):
                    out.update(_flatten(x, prefix + k + "[{}].".format(i)))
            else:
                out[prefix + k] = v
    return out


def _get(flat, keys):
    """按候选 key 顺序取值；再按后缀匹配兜底。"""
    for k in keys:
        if k in flat and flat[k] not in (None, ""):
            return flat[k]
    for k in keys:
        for fk, fv in flat.items():
            if fk.endswith("." + k) and fv not in (None, ""):
                return fv
    return None


def _to_record(platform, item):
    """把 MediaCrawler 的一条 item 宽松转换为通用记录。"""
    flat = _flatten(item)
    title = _get(flat, ["title", "desc", "caption", "content", "name", "text"]) or ""
    author = _get(flat, ["author", "nickname", "author_name", "user_name", "screen_name"]) or ""
    like = _get(flat, ["like_count", "liked_count", "digg_count", "attitudes_count", "voteup_count"]) or 0
    comment = _get(flat, ["comment_count", "comments_count", "reply_count", "reply"]) or 0
    share = _get(flat, ["share_count", "shared_count", "reposts_count"]) or 0
    favorite = _get(flat, ["collect_count", "collected_count", "favorite_count", "favorites_count"]) or 0
    play = _get(flat, ["view_count", "view", "play_count", "visits_count", "read_count"]) or 0
    url = _get(flat, ["url", "note_url", "video_url", "link", "share_url", "page_url"]) or ""
    return {
        "platform": platform,
        "title": str(title)[:200],
        "author": str(author),
        "publish_time": None,
        "duration_sec": 0,
        "play_count": play,
        "like_count": like,
        "comment_count": comment,
        "share_count": share,
        "coin_count": None,
        "favorite_count": favorite,
        "danmaku_count": None,
        "url": str(url) if url else "",
        "data_source": "real",
    }


def search(platform, keyword, count=20, timeout=600):
    """调用 MediaCrawler 搜索关键词，返回转换后的记录列表。"""
    mc = MC_PLATFORM_MAP.get(platform)
    if not mc:
        raise ValueError(f"MediaCrawler 不支持平台 {platform!r}")
    if not os.path.isdir(config.MEDIACRAWLER_DIR):
        raise RuntimeError(
            f"MediaCrawler 目录不存在：{config.MEDIACRAWLER_DIR}。"
            f"请先 git clone {config.MEDIACRAWLER_REPO}")

    cmd = [
        sys.executable, "main.py",
        "--platform", mc,
        "--type", "search",
        "--keywords", keyword,
        "--crawler_max_notes_count", str(count),
        "--save_data_option", "json",
        "--get_comment", "false",
        "--headless", "true",
    ]
    try:
        proc = subprocess.run(
            cmd, cwd=config.MEDIACRAWLER_DIR, timeout=timeout,
            capture_output=True, text=True, encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"MediaCrawler 超时（{timeout}s）")
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "")[-500:]
        raise RuntimeError(f"MediaCrawler 退出码 {proc.returncode}：{tail}")

    return _read_output(platform, mc, count)


def _read_output(platform, mc, count):
    data_dir = os.path.join(config.MEDIACRAWLER_DIR, "data", mc)
    files = sorted(glob.glob(os.path.join(data_dir, "search_*.json")),
                   key=os.path.getmtime, reverse=True)
    if not files:
        raise RuntimeError(f"MediaCrawler 未生成输出：{data_dir}/search_*.json")
    try:
        with open(files[0], encoding="utf-8") as f:
            items = json.load(f)
    except Exception:
        return []
    if isinstance(items, dict):
        items = [items]
    records = []
    for it in items or []:
        rec = _to_record(platform, it)
        if rec and rec.get("title"):
            records.append(rec)
        if len(records) >= count:
            break
    return records
