# -*- coding: utf-8 -*-
"""6 平台 scraper 注册与构造：METHODS 结构、list_methods、BaseScraper 分派。"""
import pytest

from multicrawl import REGISTRY, list_methods, list_platforms
from multicrawl.base import BaseScraper


EXPECTED = {
    "bilibili": "api", "zhihu": "api", "weibo": "api",
    "douyin": "direct", "xiaohongshu": "xhs", "kuaishou": "direct",
}


def test_registry_has_six_platforms():
    assert set(REGISTRY) == {"bilibili", "zhihu", "weibo",
                             "douyin", "xiaohongshu", "kuaishou"}
    assert len(list_platforms()) == 6


def test_all_scrapers_instantiable_without_network():
    # bilibili 的 __init__ 会访问首页拿 cookie，失败被静默吞掉（不抛异常）
    for pid, cls in REGISTRY.items():
        scraper = cls()
        assert scraper.platform == pid
        assert scraper.MC_PLATFORM  # 全部支持 MediaCrawler 候选


def test_methods_structure_and_main_tier(monkeypatch):
    from multicrawl.platforms import bilibili

    class QuietScraper(bilibili.BilibiliScraper):
        def __init__(self):
            self.opener = None  # 跳过首页请求

    monkeypatch.setitem(REGISTRY, "bilibili", QuietScraper)
    for pid, cls in REGISTRY.items():
        mlist = cls.METHODS
        assert mlist, pid
        for m in mlist:
            assert set(m) == {"id", "name", "tier"}  # 结构固定
            assert isinstance(m["tier"], int)
        # 主方式（第 1 个）的 id 符合预期
        assert mlist[0]["id"] == EXPECTED[pid]
        # 每个方式 id 都有对应 _search_<id> 实现（含 BaseScraper 的 mediacrawler）
        scraper = cls()
        for m in mlist:
            assert hasattr(scraper, f"_search_{m['id']}"), f"{pid}.{m['id']}"


def test_list_methods_single_and_all(monkeypatch):
    from multicrawl.platforms import bilibili

    class QuietScraper(bilibili.BilibiliScraper):
        def __init__(self):
            self.opener = None

    monkeypatch.setitem(REGISTRY, "bilibili", QuietScraper)
    single = list_methods("kuaishou")
    assert single[0]["id"] == "direct"
    assert single[1]["id"] == "mediacrawler"
    full = list_methods()
    assert set(full) == set(REGISTRY)
    for pid, mlist in full.items():
        assert mlist[0]["id"] == EXPECTED[pid]


def test_list_methods_unknown_platform():
    with pytest.raises(ValueError):
        list_methods("no-such-platform")


def test_base_scraper_dispatch_and_validation():
    # 未知方式报错并列出可用方式
    class Fake(BaseScraper):
        platform = "fake"
        METHODS = [{"id": "api", "name": "接口", "tier": 1}]

        def _search_api(self, keyword, count=20, credentials=None, **kw):
            return [keyword, count, credentials]

    s = Fake()
    assert s.search("kw", 3, credentials="cred") == ["kw", 3, "cred"]
    with pytest.raises(ValueError):
        s.search("kw", 3, method="nope")


def test_mediacrawler_method_requires_mc_platform():
    # MC_PLATFORM 为 None 的平台（如微信）不支持 mediacrawler 方式
    class NoMC(BaseScraper):
        platform = "no-mc"
        METHODS = [{"id": "mediacrawler", "name": "MC", "tier": 4}]
        MC_PLATFORM = None

    with pytest.raises(ValueError):
        NoMC().search("kw", 3, method="mediacrawler")
