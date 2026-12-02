# -*- coding: utf-8 -*-
"""平台采集器基类。

每个平台支持一种或多种爬取方式（method），由用户选择：

- 主方式（按平台）：第 1 档纯 HTTP（B站/知乎/微博）、第 2 档本地签名（抖音/小红书）、
  第 3 档页面算签名直连（快手）
- 候选项：MediaCrawler（第三方框架，Playwright 浏览器爬取，覆盖 6 平台）

明确不使用「浏览器交互 + 监听接口」方案（易触发风控）。
"""


class BaseScraper:
    platform = ""
    # 可用方式：[{"id", "name", "tier"}]；id 对应 _search_<id> 方法，子类覆盖
    METHODS = [{"id": "api", "name": "接口直连", "tier": 1}]
    # MediaCrawler 平台映射（bili/dy/ks/wb/xhs/zhihu），None 表示不支持
    MC_PLATFORM = None

    def search(self, keyword, count=20, credentials=None, method=None, **kwargs):
        method = method or self.METHODS[0]["id"]
        ids = [m["id"] for m in self.METHODS]
        if method not in ids:
            raise ValueError(f"{self.platform} 方式 {method!r} 不可用，可用：{ids}")
        return getattr(self, f"_search_{method}")(keyword, count, credentials=credentials, **kwargs)

    def _search_mediacrawler(self, keyword, count=20, credentials=None, **kwargs):
        if not self.MC_PLATFORM:
            raise ValueError(f"{self.platform} 不支持 MediaCrawler 方式")
        from . import mediacrawler
        return mediacrawler.search(self.platform, keyword, count, credentials=credentials)

    def _require(self, value, what):
        if not value:
            raise RuntimeError(f"{self.platform} 缺少 {what}")
        return value
