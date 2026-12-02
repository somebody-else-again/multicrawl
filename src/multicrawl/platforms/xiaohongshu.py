# -*- coding: utf-8 -*-
"""小红书采集器：Spider_XHS 本地签名（x-s / x-t），node 跑签名 JS。"""
import sys
from datetime import datetime, timezone, timedelta

from .. import config
from ..auth import mark_expired
from ..base import BaseScraper
from ..config import get_cred


class XiaohongshuScraper(BaseScraper):
    platform = "xiaohongshu"
    METHODS = [
        {"id": "xhs", "name": "Spider_XHS签名", "tier": 2},
        {"id": "mediacrawler", "name": "MediaCrawler", "tier": 4},
    ]
    MC_PLATFORM = "xhs"

    def _cookie(self, credentials):
        c = get_cred(credentials, "xhs_cookie")
        if not c:
            raise RuntimeError(
                "小红书需要完整登录 Cookie（web_session / a1 / webId / gid / websectiga / xsecappid），"
                "请通过 Credentials(xhs_cookie=...) 或环境变量 MULTICRAWL_XHS_COOKIE 提供")
        return c

    def _import_spider(self):
        if config.SPIDER_XHS_DIR not in sys.path:
            sys.path.insert(0, config.SPIDER_XHS_DIR)
        if not config.ensure_node():
            raise RuntimeError("小红书签名需要 node 在 PATH（node.exe 不可用）")
        try:
            from apis.xhs_pc_apis import XHS_Apis
            try:
                from xhs_utils.xhs_pc import XHSPcAuth
            except ImportError:
                from xhs_utils.xhs_pc.auth import XHSPcAuth
            return XHS_Apis, XHSPcAuth
        except ImportError as e:  # noqa: BLE001
            raise RuntimeError(
                f"小红书需要 Spider_XHS 库（{config.SPIDER_XHS_DIR} 不存在或依赖未装）") from e

    def _search_xhs(self, keyword, count=20, credentials=None, **kwargs):
        XHS_Apis, XHSPcAuth = self._import_spider()
        cookie = self._cookie(credentials)
        auth = XHSPcAuth.from_cookie(cookie)  # 内部已 bootstrap 填 user_id
        api = XHS_Apis(auth)
        import inspect
        try:
            sig = inspect.signature(api.search_some_note)
        except (ValueError, TypeError):
            sig = "<unknown>"
        try:
            success, msg, notes = api.search_some_note(keyword, count, 0, 0, 0, 0, 0, None)
        except TypeError as e:
            raise RuntimeError(f"Spider_XHS search_some_note 签名不匹配（{sig}）：{e}") from e
        except Exception as e:  # noqa: BLE001
            msg = str(e)
            if self._is_account_restricted(msg):
                # 账号风控 ≠ 登录态失效：凭证保留，提示用户去网页端完成人机验证
                raise RuntimeError(
                    "小红书账号触发风控（无搜索权限），登录态已保留。"
                    "请打开 xiaohongshu.com 网页完成人机验证后重试") from e
            if self._is_expired(msg):
                mark_expired("xiaohongshu", f"搜索失败：{msg[:80]}")
                raise RuntimeError(
                    "小红书登录态已过期，已清除凭证，请重新扫码登录（UI 面板点「扫码登录」）") from e
            raise RuntimeError(f"小红书搜索失败: {msg}") from e
        if not success:
            msg = str(msg)
            if self._is_account_restricted(msg):
                # 账号风控：保留凭证，仅提示
                raise RuntimeError(
                    "小红书账号触发风控（无搜索权限），登录态已保留。"
                    "请打开 xiaohongshu.com 网页完成人机验证后重试")
            if self._is_expired(msg):
                mark_expired("xiaohongshu", f"搜索失败：{msg[:80]}")
                raise RuntimeError(
                    "小红书登录态已过期，已清除凭证，请重新扫码登录（UI 面板点「扫码登录」）")
            raise RuntimeError(f"小红书搜索失败: {msg}")
        return [self._parse(n) for n in (notes or []) if n]

    @staticmethod
    def _is_account_restricted(msg):
        """账号风控（无搜索权限）——不是登录态失效，不能清凭证。"""
        return any(w in msg for w in ("没有权限", "权限访问"))

    @staticmethod
    def _is_expired(msg):
        """判断 Spider_XHS 返回的错误是否为登录态失效（cookie 过期/无效）。"""
        return any(w in msg for w in ("登录", "cookie", "Cookie",
                                      "session", "已过期", "失效", "过期"))

    def _parse(self, data):
        card = data.get("note_card") or {}
        if not card:
            return None
        interact = card.get("interact_info") or {}
        note_id = data.get("id") or card.get("note_id")
        title = (card.get("display_title") or card.get("title") or "").strip() or "无标题"
        ts = card.get("time") or 0
        pub = datetime.fromtimestamp(ts, tz=timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S") if ts else ""
        return {
            "platform": "xiaohongshu",
            "title": title[:150],
            "author": (card.get("user") or {}).get("nickname", ""),
            "publish_time": pub,
            "duration_sec": 0,
            "play_count": None,   # 浏览量需详情页
            "like_count": interact.get("liked_count") or 0,
            "comment_count": interact.get("comment_count") or 0,
            "share_count": interact.get("share_count") or 0,
            "coin_count": None,
            "favorite_count": interact.get("collected_count") or 0,
            "danmaku_count": None,
            "url": (data.get("url") or f"https://www.xiaohongshu.com/explore/{note_id}") if note_id else "",
            "data_source": "real",
        }
