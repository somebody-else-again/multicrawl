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


def test_search_skips_none_records(env):
    """平台解析器返回 None 条目（如小红书无 note_card 的广告卡）时 search() 要跳过而不是炸。"""
    from multicrawl.platforms import bilibili as bili

    class Fake:
        def search(self, keyword, count, **kw):
            return [
                None,
                {"platform": "bilibili", "title": "a", "author": "A",
                 "url": "https://www.bilibili.com/video/BV1"},
                None,
            ]

    bili.BilibiliScraper.search = Fake().search
    try:
        out = search("bilibili", "AI", 20, credentials=env["credentials"])
    finally:
        del bili.BilibiliScraper.search
    assert [r["title"] for r in out] == ["a"]


def test_save_records_strips_lone_surrogate(tmp_path):
    """调用方自构 dict 带孤立 surrogate 时导出不能 UnicodeEncodeError。"""
    from multicrawl import save_records
    p = tmp_path / "dirty.csv"
    save_records([{"platform": "x", "title": "ab\udcafcd", "author": "a",
                   "url": "u", "keyword": "k"}], str(p))
    lines = p.read_text(encoding="utf-8-sig").splitlines()
    assert "abcd" in lines[1]
    assert "\udcaf" not in lines[1]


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


# ---------- 小红书：风控 / 失效 / 其他 三路分类（真实错误消息格式） ----------

_XHS_CASES = [
    # (msg, 期望: "keep"=保留凭证 / "expire"=清凭证 / "plain"=普通错误)
    ("bootstrap user/me failed: 登录已过期", "expire"),
    ("bootstrap user/me failed: 登录状态已过期，请重新登录", "expire"),
    ("bootstrap user/me failed: 未登录", "expire"),
    ("HTTP 401 Client Error: Unauthorized for url: https://edith.xiaohongshu.com", "expire"),
    ("HTTP 403 Client Error: Forbidden for url: https://edith.xiaohongshu.com", "expire"),
    ("session 已过期", "expire"),
    ("您当前登录的账号没有权限访问", "keep"),
    ("bootstrap user/me failed: 没有权限访问", "keep"),
    ("HTTP 461 Client Error: Unauthorized for url: https://edith.xiaohongshu.com", "keep"),
    ("HTTP 471 Client Error: Unprocessable Entity for url: ...", "keep"),
    ("bootstrap user/me failed: 操作频繁，请稍后再试", "keep"),
    ("bootstrap user/me failed: 登录信息已失效（需要安全验证）", "keep"),
    ("bootstrap user/me failed: verifyuuid 12345", "keep"),
    ("Node runtime failed: ...", "plain"),
    ("HTTPSConnectionPool(host='edith.xiaohongshu.com', port=443): Max retries exceeded", "plain"),
    ("bootstrap user/me failed: 系统错误", "plain"),
]


@pytest.mark.parametrize("msg,expect", _XHS_CASES)
def test_xhs_failure_classification(env, monkeypatch, msg, expect):
    """小红书错误三路分类：风控（保留）/ 失效（清凭证）/ 其他（不清不标）。

    关键回归点：
    - HTTP 401/403 必须判失效（原先只匹配中文，401/403 落入「普通」导致永远失败却显示 ready）；
    - HTTP 461/471 与「需要安全验证」必须判风控（原「失效」子串会误清有效凭证）。
    """
    from multicrawl import config
    from multicrawl.platforms import xiaohongshu

    config.save_credentials(config.Credentials(xhs_cookie="web_session=ok"))
    s = xiaohongshu.XiaohongshuScraper.__new__(xiaohongshu.XiaohongshuScraper)

    class FakeApi:
        def __init__(self, auth):
            pass

        def search_some_note(self, keyword, count, *args, **kwargs):
            return False, msg, None

    class FakeAuth:
        @classmethod
        def from_cookie(cls, cookie):
            return object()

    monkeypatch.setattr(s, "_import_spider", lambda: (FakeApi, FakeAuth))
    with pytest.raises(RuntimeError) as ei:
        s._search_xhs("AI", 20, credentials=config.load_credentials())
    text = str(ei.value)
    c = config.load_credentials()
    if expect == "keep":
        assert "风控" in text and "已保留" in text
        assert c.xhs_cookie == "web_session=ok" and "xiaohongshu" not in c.expired
    elif expect == "expire":
        assert "已清除凭证" in text
        assert c.xhs_cookie == "" and "xiaohongshu" in c.expired
    else:
        assert "搜索失败" in text and "已清除" not in text and "风控" not in text
        assert c.xhs_cookie == "web_session=ok" and "xiaohongshu" not in c.expired


# ---------- 抖音：401 清凭证 / 403 保留 / status_code≠0 有数据保留 / 首页空按 nil_type 分流 ----------

class _FakeCurlResp:
    def __init__(self, status=200, payload=None):
        self.status_code = status
        self._p = payload if payload is not None else {}
        self.headers = {"x-tt-logid": "fake-logid-001"}

    def json(self):
        return self._p


def _install_fake_curl_cffi(monkeypatch, responses):
    """注入假的 curl_cffi.requests，按调用顺序返回 responses。"""
    import sys
    import types
    from multicrawl.platforms import douyin as dy

    fake_curl_cffi = types.ModuleType("curl_cffi")
    fake_curl_cffi.__path__ = []
    fake_requests = types.ModuleType("curl_cffi.requests")
    fake_requests.__path__ = []
    calls = []

    def get(url, params=None, headers=None, impersonate=None, timeout=None):
        calls.append(url)
        return responses[len(calls) - 1]
    fake_requests.get = get
    fake_curl_cffi.requests = fake_requests
    monkeypatch.setitem(sys.modules, "curl_cffi", fake_curl_cffi)
    monkeypatch.setitem(sys.modules, "curl_cffi.requests", fake_requests)
    monkeypatch.setattr(dy.time, "sleep", lambda s: None)
    return calls


def test_douyin_401_marks_expired(env, monkeypatch):
    from multicrawl import config
    from multicrawl.platforms.douyin import DouyinScraper

    config.save_credentials(config.Credentials(douyin_cookie="sessionid=x", douyin_ms_token="m"))
    _install_fake_curl_cffi(monkeypatch, [_FakeCurlResp(401)])
    s = DouyinScraper()
    with pytest.raises(RuntimeError, match="已清除凭证"):
        s._search_direct("AI", 5, credentials=config.load_credentials())
    c = config.load_credentials()
    assert c.douyin_cookie == "" and "douyin" in c.expired


def test_douyin_403_keeps_credentials(env, monkeypatch):
    """403 多为 a_bogus 签名 / verifyFp 风控，不是登录失效 → 保留凭证。"""
    from multicrawl import config
    from multicrawl.platforms.douyin import DouyinScraper

    config.save_credentials(config.Credentials(douyin_cookie="sessionid=x", douyin_ms_token="m"))
    _install_fake_curl_cffi(monkeypatch, [_FakeCurlResp(403)])
    s = DouyinScraper()
    with pytest.raises(RuntimeError, match="403.*已保留"):
        s._search_direct("AI", 5, credentials=config.load_credentials())
    c = config.load_credentials()
    assert c.douyin_cookie == "sessionid=x" and "douyin" not in c.expired


def test_douyin_status_code_nonzero_with_data_keeps(env, monkeypatch):
    """status_code≠0 但 data 非空：按部分结果解析，不清凭证。"""
    from multicrawl import config
    from multicrawl.platforms.douyin import DouyinScraper

    config.save_credentials(config.Credentials(douyin_cookie="sessionid=x", douyin_ms_token="m"))
    payload = {"status_code": 2483, "status_msg": "风控降级",
               "data": [{"aweme_info": {"aweme_id": "1", "desc": "hello", "author": {"nickname": "A"}}}]}
    _install_fake_curl_cffi(monkeypatch, [_FakeCurlResp(200, payload),
                                   _FakeCurlResp(200, {"status_code": 0, "data": []}),
                                          _FakeCurlResp(200, {"status_code": 0, "data": []})])
    s = DouyinScraper()
    out = s._search_direct("AI", 5, credentials=config.load_credentials())
    assert len(out) == 1 and out[0]["title"] == "hello"
    c = config.load_credentials()
    assert c.douyin_cookie == "sessionid=x" and "douyin" not in c.expired


def test_douyin_empty_with_verify_nil_keeps(env, monkeypatch):
    """首页空 + search_nil_type=verify_* → 风控，保留凭证。"""
    from multicrawl import config
    from multicrawl.platforms.douyin import DouyinScraper

    config.save_credentials(config.Credentials(douyin_cookie="sessionid=x", douyin_ms_token="m"))
    payload = {"status_code": 0, "data": [], "search_nil_info": {"search_nil_type": "verify_check"}}
    _install_fake_curl_cffi(monkeypatch, [_FakeCurlResp(200, payload)])
    s = DouyinScraper()
    with pytest.raises(RuntimeError, match="风控.*已保留"):
        s._search_direct("AI", 5, credentials=config.load_credentials())
    c = config.load_credentials()
    assert c.douyin_cookie == "sessionid=x" and "douyin" not in c.expired


def test_douyin_empty_without_nil_marks_expired(env, monkeypatch):
    """首页空且无 nil_type（含 status_code≠0）→ 登录态失效，清凭证。"""
    from multicrawl import config
    from multicrawl.platforms.douyin import DouyinScraper

    config.save_credentials(config.Credentials(douyin_cookie="sessionid=x", douyin_ms_token="m"))
    payload = {"status_code": 8, "status_msg": "x", "data": []}
    _install_fake_curl_cffi(monkeypatch, [_FakeCurlResp(200, payload),
                                          _FakeCurlResp(200, payload)])
    s = DouyinScraper()
    with pytest.raises(RuntimeError, match="已清除凭证"):
        s._search_direct("AI", 5, credentials=config.load_credentials())
    c = config.load_credentials()
    assert c.douyin_cookie == "" and "douyin" in c.expired
    assert "status_code=8" in c.expired["douyin"]      # reason 带业务码便于排查


# ---------- 快手：result≠1 只在文案明确「未登录」时清凭证 ----------

def _install_fake_playwright(monkeypatch, responses, cookie_str="userId=1; kuaishou.server.webday7_st=ok"):
    """注入假的 playwright.sync_api + httpx；page 对象满足 _sign / goto / wait_for 需求。"""
    import sys
    import types
    from multicrawl.platforms import kuaishou as ks

    class FakePage:
        def add_init_script(self, s):
            pass

        def goto(self, url, timeout=None, wait_until=None):
            return None

        def wait_for_function(self, expr, timeout=None):
            return True

        def reload(self, wait_until=None):
            return None

        def evaluate(self, expr, arg=None):
            return "SIGN"

    class FakeCtx:
        def new_page(self):
            return FakePage()

        def cookies(self, url):
            return [{"name": n.split("=")[0].strip(), "value": n.split("=", 1)[1]} for n in cookie_str.split(";")]

        def add_cookies(self, c):
            pass

        def close(self):
            pass

    class FakeBrowser:
        def new_context(self, user_agent=None):
            return FakeCtx()

        def close(self):
            pass

    class FakePW:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        chromium = type("C", (), {"launch": staticmethod(lambda **kw: FakeBrowser()),
                                  "launch_persistent_context": staticmethod(lambda *a, **kw: FakeCtx())})

    fake_pw = types.ModuleType("playwright")
    fake_sync = types.ModuleType("playwright.sync_api")
    fake_sync.sync_playwright = lambda: FakePW()
    fake_httpx = types.ModuleType("httpx")
    calls = []

    def post(url, headers=None, data=None, timeout=None):
        calls.append(url)
        return responses[len(calls) - 1]
    fake_httpx.post = post
    monkeypatch.setitem(sys.modules, "playwright", fake_pw)
    monkeypatch.setitem(sys.modules, "playwright.sync_api", fake_sync)
    monkeypatch.setitem(sys.modules, "httpx", fake_httpx)
    monkeypatch.setattr(ks.config, "ensure_playwright_node", lambda: None)
    monkeypatch.setattr(ks.time, "sleep", lambda s: None)
    return calls


def test_kuaishou_result_nonlogin_text_marks_expired(env, monkeypatch):
    from multicrawl import config
    from multicrawl.platforms.kuaishou import KuaishouScraper

    config.save_credentials(config.Credentials(kuaishou_cookie="userId=1"))
    _install_fake_playwright(monkeypatch, [_FakeCurlResp(200, {"result": 2, "error_msg": "用户未登录"})])
    s = KuaishouScraper()
    with pytest.raises(RuntimeError, match="已清除凭证"):
        s._search_direct("AI", 5, credentials=config.load_credentials())
    c = config.load_credentials()
    assert c.kuaishou_cookie == "" and "kuaishou" in c.expired


def test_kuaishou_result_other_keeps(env, monkeypatch):
    """result≠1 但文案不是登录类（风控/签名）→ 保留凭证。"""
    from multicrawl import config
    from multicrawl.platforms.kuaishou import KuaishouScraper

    config.save_credentials(config.Credentials(kuaishou_cookie="userId=1"))
    _install_fake_playwright(monkeypatch, [_FakeCurlResp(200, {"result": 5, "error_msg": "签名校验失败"})])
    s = KuaishouScraper()
    with pytest.raises(RuntimeError, match="已保留"):
        s._search_direct("AI", 5, credentials=config.load_credentials())
    c = config.load_credentials()
    assert c.kuaishou_cookie == "userId=1" and "kuaishou" not in c.expired


def test_kuaishou_result_no_text_keeps(env, monkeypatch):
    """result≠1 且无任何文案 → 保留凭证（不臆断为登录失效）。"""
    from multicrawl import config
    from multicrawl.platforms.kuaishou import KuaishouScraper

    config.save_credentials(config.Credentials(kuaishou_cookie="userId=1"))
    _install_fake_playwright(monkeypatch, [_FakeCurlResp(200, {"result": 0})])
    s = KuaishouScraper()
    with pytest.raises(RuntimeError, match="已保留"):
        s._search_direct("AI", 5, credentials=config.load_credentials())
    c = config.load_credentials()
    assert c.kuaishou_cookie == "userId=1" and "kuaishou" not in c.expired
