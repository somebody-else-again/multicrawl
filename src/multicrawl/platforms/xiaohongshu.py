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
        auth = XHSPcAuth.from_cookie(cookie)  # 内部已 bootstrap 填 user_id（失败会抛 RuntimeError）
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
            raise self._classify_failure(msg) from e
        if not success:
            raise self._classify_failure(str(msg))
        # 过滤的是 _parse 的输出（note_card 缺失时返回 None），不是输入：
        # 搜索结果里混有广告/置顶卡片等无 note_card 的条目，会炸 normalize_record
        return [r for r in (self._parse(n) for n in (notes or []) if n) if r]

    def _classify_failure(self, msg):
        """把 Spider_XHS 的错误消息分三路：风控（保留凭证）/ 失效（清凭证）/ 其他。

        返回一个已构造好的 RuntimeError，由调用方 raise；需要 mark_expired 的
        分支在这里直接调用（与原实现一致）。
        """
        if self._is_account_restricted(msg):
            # 账号风控 ≠ 登录态失效：凭证保留，提示用户去网页端完成人机验证
            return RuntimeError(
                f"小红书账号触发风控（{msg[:80]}），登录态已保留。"
                "请打开 xiaohongshu.com 网页完成人机验证后重试")
        if self._is_expired(msg):
            mark_expired("xiaohongshu", f"搜索失败：{msg[:80]}")
            return RuntimeError(
                "小红书登录态已过期，已清除凭证，请重新扫码登录（UI 面板点「扫码登录」）")
        return RuntimeError(f"小红书搜索失败: {msg}")

    # 账号风控（不是登录态失效，不能清凭证）：
    #   - 平台中文文案「没有权限」「权限访问」（现有判据）
    #   - HTTP 461/471：小红书风控验证码（Spider_XHS xhs_pc_apis.py:300 与
    #     MediaCrawler xhs/client.py:158 都把它判为 CAPTCHA），curl_cffi
    #     raise_for_status 抛出的异常文本形如 "HTTP 461 Client Error: ..."
    _RESTRICTED_WORDS = ("没有权限", "权限访问", "HTTP 461", "HTTP 471",
                         "verifyuuid", "verify_type", "需要安全验证", "操作频繁")
    # 登录态失效：明确的中文文案 + HTTP 401/403（cookie 失效时 edith 接口直接拒绝）
    _EXPIRED_WORDS = ("登录已过期", "登录状态已过期", "登录态已失效", "登录信息已失效",
                      "请重新登录", "未登录", "cookie 无效", "cookie已失效", "Cookie 无效",
                      "session 已过期", "session已过期", "HTTP 401", "HTTP 403")

    @classmethod
    def _is_account_restricted(cls, msg):
        """账号风控（无搜索权限 / 需安全验证）——不是登录态失效，不能清凭证。"""
        return any(w in msg for w in cls._RESTRICTED_WORDS)

    @classmethod
    def _is_expired(cls, msg):
        """判断 Spider_XHS 返回的错误是否为登录态失效（cookie 过期/无效）。

        注意匹配顺序：调用方必须先查 _is_account_restricted 再查本函数。
        原先这里用 "登录"/"失效" 这种宽泛子串，会把风控文案
        「登录信息已失效（需要安全验证）」误判成登录态失效而清掉有效凭证。
        """
        return any(w in msg for w in cls._EXPIRED_WORDS)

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
            "share_count": interact.get("shared_count") or 0,
            "coin_count": None,
            "favorite_count": interact.get("collected_count") or 0,
            "danmaku_count": None,
            "url": (data.get("url") or f"https://www.xiaohongshu.com/explore/{note_id}") if note_id else "",
            "data_source": "real",
        }
