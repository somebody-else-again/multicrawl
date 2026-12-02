# -*- coding: utf-8 -*-
"""顶层 API：search 去重、search_report 报告与历史、search_all 容错。"""
import pytest

from multicrawl import (search, search_all, search_report, list_platforms,
                        list_methods)


def test_list_platforms_and_methods():
    plats = list_platforms()
    assert "bilibili" in plats and "douyin" in plats and len(plats) == 6
    assert list_methods("bilibili")[0]["id"] == "api"
    assert set(list_methods()) == set(plats)


def test_search_dedups_by_url(env):
    from multicrawl.platforms import bilibili as bili

    class Fake:
        def search(self, keyword, count, **kw):
            return [
                {"platform": "bilibili", "title": "a", "author": "A",
                 "url": "https://www.bilibili.com/video/BV1"},
                {"platform": "bilibili", "title": "b", "author": "B",
                 "url": "https://www.bilibili.com/video/BV2"},
                {"platform": "bilibili", "title": "a2", "author": "A",
                 "url": "https://www.bilibili.com/video/BV1"},
            ]

    bili.BilibiliScraper.search = Fake().search
    try:
        out = search("bilibili", "AI", 20, credentials=env["credentials"])
    finally:
        del bili.BilibiliScraper.search
    assert [r["title"] for r in out] == ["a", "b"]
    assert out[0]["keyword"] == "AI"
    assert out[0]["content_type"] in ("横屏中长视频", "竖屏短视频")  # infer 已补全


def test_search_report_records_history(env):
    from multicrawl.platforms import bilibili as bili

    class Fake:
        def search(self, keyword, count, **kw):
            return [{"platform": "bilibili", "title": "a", "author": "A",
                     "url": "https://www.bilibili.com/video/BV9",
                     "publish_time": "", "duration_sec": 60,
                     "play_count": 1, "like_count": 1}]

    bili.BilibiliScraper.search = Fake().search
    try:
        records, report, batch_id = search_report(
            "AI", 5, platforms=["bilibili"], credentials=env["credentials"])
    finally:
        del bili.BilibiliScraper.search

    assert len(records) == 1
    assert report["bilibili"]["ok"] is True
    assert report["bilibili"]["count"] == 1
    assert batch_id  # record=True 默认写历史
    from multicrawl import history
    entries = history.list_history(10)
    assert entries and entries[0]["batch_id"] == batch_id


def test_search_report_failure_goes_to_report(env):
    from multicrawl.platforms import bilibili as bili

    def boom(self, keyword, count, **kw):
        raise RuntimeError("模拟失败")

    bili.BilibiliScraper.search = boom
    try:
        records, report, batch_id = search_report(
            "AI", 5, platforms=["bilibili"], credentials=env["credentials"])
    finally:
        del bili.BilibiliScraper.search
    assert records == []
    assert report["bilibili"]["ok"] is False
    assert "模拟失败" in report["bilibili"]["error"]
    assert batch_id  # 失败也写历史（痕迹可查）


def test_search_all_is_silent_compatible(env):
    from multicrawl.platforms import bilibili as bili

    bili.BilibiliScraper.search = lambda self, *a, **kw: []
    try:
        out = search_all("AI", 3, platforms=["bilibili"], credentials=env["credentials"])
    finally:
        del bili.BilibiliScraper.search
    assert out == []
    # search_all 不写历史（record=False）
    from multicrawl import history
    assert history.list_history(10) == []


def test_unknown_platform_raises():
    with pytest.raises(ValueError):
        search("no-such-platform", "AI", 20)


def test_bilibili_duration_parse(env):
    from multicrawl.platforms.bilibili import BilibiliScraper
    s = BilibiliScraper.__new__(BilibiliScraper)  # 不触发 __init__ 网络请求
    assert s._parse_duration("18:48") == 1128
    assert s._parse_duration("1:02:03") == 3723
    assert s._parse_duration("05") == 0
    assert s._parse_duration("") == 0
    assert s._parse_duration(None) == 0


def test_bilibili_from_meta_zero_extra_requests(env):
    from multicrawl.platforms.bilibili import BilibiliScraper
    s = BilibiliScraper.__new__(BilibiliScraper)
    v = {"author": "UP主", "pubdate": 1767225600, "duration": "18:48",
         "play": 100, "like": 20, "review": 5, "favorites": 8, "danmaku": 3}
    r = s._from_meta("BV123", "标题", v)
    assert r["author"] == "UP主"
    assert r["duration_sec"] == 1128
    assert r["publish_time"] == "2026-01-01 08:00:00"  # 1767225600 = 2026-01-01 00:00 UTC
    assert r["play_count"] == 100 and r["like_count"] == 20
    assert r["comment_count"] == 5 and r["favorite_count"] == 8
    assert r["danmaku_count"] == 3
    assert r["share_count"] is None and r["coin_count"] is None
    assert r["url"] == "https://www.bilibili.com/video/BV123"


# ---------- 登录态失效：采集器识别后清除凭证 ----------

def test_zhihu_401_marks_expired(env, monkeypatch):
    """知乎搜索接口 401 → mark_expired + 抛「请重新扫码」错误。"""
    from urllib.error import HTTPError
    from multicrawl import config
    from multicrawl.platforms import zhihu

    config.save_credentials(config.Credentials(zhihu_cookie="z_c0=bad"))
    s = zhihu.ZhihuScraper.__new__(zhihu.ZhihuScraper)

    def boom(url, cookie):
        raise HTTPError(url, 401, "Unauthorized", {}, None)

    monkeypatch.setattr(s, "_fetch", boom)
    with pytest.raises(RuntimeError, match="请重新扫码登录"):
        s._search_api("AI", 20, credentials=config.load_credentials())
    c = config.load_credentials()
    assert c.zhihu_cookie == ""                      # 失效凭证已清除
    assert c.expired.get("zhihu")                    # 且有失效标记


def test_weibo_visitor_system_marks_expired(env, monkeypatch):
    """微博返回 Sina Visitor System（通行证验证页）→ 清除凭证并抛错。"""
    import pytest
    from multicrawl import config
    from multicrawl.platforms import weibo

    config.save_credentials(config.Credentials(weibo_cookie="SUB=bad"))
    s = weibo.WeiboScraper.__new__(weibo.WeiboScraper)

    class FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b"<html><title>Sina Visitor System</title></html>"

    monkeypatch.setattr(weibo.urllib.request, "urlopen", lambda req, timeout: FakeResp())
    with pytest.raises(RuntimeError, match="请重新扫码登录"):
        s._search_api("AI", 20, credentials=config.load_credentials())
    c = config.load_credentials()
    assert c.weibo_cookie == ""
    assert "weibo" in c.expired


def test_weibo_non_json_marks_expired(env, monkeypatch):
    """微博搜索返回非 JSON（登录态异常）→ 同样清除凭证。"""
    import pytest
    from multicrawl import config
    from multicrawl.platforms import weibo

    config.save_credentials(config.Credentials(weibo_cookie="SUB=bad"))
    s = weibo.WeiboScraper.__new__(weibo.WeiboScraper)

    class FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b"not-json"

    monkeypatch.setattr(weibo.urllib.request, "urlopen", lambda req, timeout: FakeResp())
    with pytest.raises(RuntimeError, match="请重新扫码登录"):
        s._search_api("AI", 20, credentials=config.load_credentials())
    assert config.load_credentials().weibo_cookie == ""
    assert "weibo" in config.load_credentials().expired


# ---------- 小红书：账号风控与登录态失效分开处理 ----------

def test_xhs_restricted_keeps_credentials(env, monkeypatch):
    """小红书「没有权限访问」= 账号风控 → 保留凭证，不清除、不标记失效。"""
    from multicrawl import config
    from multicrawl.platforms import xiaohongshu

    config.save_credentials(config.Credentials(xhs_cookie="web_session=ok"))
    s = xiaohongshu.XiaohongshuScraper.__new__(xiaohongshu.XiaohongshuScraper)

    class FakeApi:
        def __init__(self, auth):
            pass

        def search_some_note(self, keyword, count, *args, **kwargs):
            return False, "您当前登录的账号没有权限访问", None

    class FakeAuth:
        @classmethod
        def from_cookie(cls, cookie):
            return object()

    monkeypatch.setattr(s, "_import_spider", lambda: (FakeApi, FakeAuth))
    with pytest.raises(RuntimeError, match="风控"):
        s._search_xhs("AI", 20, credentials=config.load_credentials())
    c = config.load_credentials()
    assert c.xhs_cookie == "web_session=ok"   # 凭证保留
    assert "xiaohongshu" not in c.expired     # 不标记失效


def test_xhs_expired_message_still_marks(env, monkeypatch):
    """小红书「登录状态已过期」等文案 → 仍走失效分支，清凭证。"""
    from multicrawl import config
    from multicrawl.platforms import xiaohongshu

    config.save_credentials(config.Credentials(xhs_cookie="web_session=bad"))
    s = xiaohongshu.XiaohongshuScraper.__new__(xiaohongshu.XiaohongshuScraper)

    class FakeApi:
        def __init__(self, auth):
            pass

        def search_some_note(self, keyword, count, *args, **kwargs):
            return False, "登录状态已过期，请重新登录", None

    class FakeAuth:
        @classmethod
        def from_cookie(cls, cookie):
            return object()

    monkeypatch.setattr(s, "_import_spider", lambda: (FakeApi, FakeAuth))
    with pytest.raises(RuntimeError, match="请重新扫码登录"):
        s._search_xhs("AI", 20, credentials=config.load_credentials())
    c = config.load_credentials()
    assert c.xhs_cookie == ""                 # 凭证清除
    assert "xiaohongshu" in c.expired         # 有失效标记
