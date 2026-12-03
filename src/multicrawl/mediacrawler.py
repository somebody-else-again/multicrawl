# -*- coding: utf-8 -*-
"""MediaCrawler 候选项：subprocess 调用 MediaCrawler 搜索，读取 JSON 输出并转换为通用记录。

MediaCrawler 是第三方开源框架（https://github.com/NanmiCoder/MediaCrawler），
覆盖 bilibili/douyin/kuaishou/weibo/xiaohongshu/zhihu 等平台，用 Playwright 浏览器爬取。
这里作为「候选项」：当各平台签名直连方式失效时，可切到 MediaCrawler。

集成约定（不修改 MediaCrawler 目录内任何文件）：
- 浏览器：multicrawl 预启动独立 profile 的 CDP 浏览器（msedge），MediaCrawler 以
  CDP_CONNECT_EXISTING 连接；结束由 multicrawl 回收进程。
- 数据输出：重定向到用户目录 ~/.multicrawl/mc_out（MediaCrawler 目录零写入）。
- 凭证：用户扫码登录态（credentials.json）转为 cookie 串注入（--lt cookie 等效）。
"""
import glob
import json
import os
import subprocess
import sys
import time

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

# 各平台 store 写输出目录用的名字（与 MC 进程参数名不一定一致）
MC_OUTPUT_DIR = {
    "bilibili": "bili",
    "douyin": "douyin",
    "kuaishou": "kuaishou",
    "weibo": "weibo",
    "xiaohongshu": "xhs",
    "zhihu": "zhihu",
}

# 平台 -> Credentials 字段名（cookie 串）
COOKIE_FIELD = {
    "zhihu": "zhihu_cookie",
    "weibo": "weibo_cookie",
    "douyin": "douyin_cookie",
    "xiaohongshu": "xhs_cookie",
    "kuaishou": "kuaishou_cookie",
}

CDP_PORT = 9333
CDP_PROFILE = os.path.join(config.USER_DATA_DIR, "mc_cdp_profile")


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


def _to_int(v):
    """字符串/浮点数字统一转 int（weibo 的 liked_count 是字符串）。"""
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


def _to_record(platform, item):
    """把 MediaCrawler 的一条 item 宽松转换为通用记录。"""
    flat = _flatten(item)
    title = _get(flat, ["title", "desc", "caption", "content", "name", "text"]) or ""
    author = _get(flat, ["author", "nickname", "user_nickname", "author_name", "user_name", "screen_name"]) or ""
    like = _get(flat, ["like_count", "liked_count", "digg_count", "attitudes_count", "voteup_count"]) or 0
    comment = _get(flat, ["comment_count", "comments_count", "reply_count", "reply"]) or 0
    share = _get(flat, ["share_count", "shared_count", "reposts_count"]) or 0
    favorite = _get(flat, ["collect_count", "collected_count", "favorite_count", "favorites_count"]) or 0
    play = _get(flat, ["view_count", "view", "play_count", "visits_count", "read_count"]) or 0
    url = _get(flat, ["url", "content_url", "note_url", "video_url", "link", "share_url", "page_url"]) or ""
    publish_time = None
    ts = _get(flat, ["created_time", "publish_time", "create_time", "publish_timestamp", "time"])
    if isinstance(ts, (int, float)) and ts > 0:
        try:
            import datetime
            if ts > 1e12:  # 毫秒
                ts = ts / 1000
            publish_time = datetime.datetime.fromtimestamp(ts).isoformat()
        except (ValueError, OSError, OverflowError):
            pass
    return {
        "platform": platform,
        "title": str(title)[:200],
        "author": str(author),
        "publish_time": publish_time,
        "duration_sec": 0,
        "play_count": _to_int(play),
        "like_count": _to_int(like),
        "comment_count": _to_int(comment),
        "share_count": _to_int(share),
        "coin_count": None,
        "favorite_count": _to_int(favorite),
        "danmaku_count": None,
        "url": str(url) if url else "",
        "data_source": "real",
    }


def _find_edge():
    """查找本机 Edge 可执行文件（CDP 预启动用）。"""
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
        if base:
            p = os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe")
            if os.path.isfile(p):
                return p
    return None


def _edge_running(port=CDP_PORT):
    try:
        import urllib.request
        with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/json/version", timeout=2) as r:
            return r.status == 200
    except Exception:
        return False


def _start_edge():
    """预启动带独立 profile 的 Edge CDP 浏览器，返回 Popen（失败返回 None）。"""
    edge = _find_edge()
    if not edge:
        return None
    if _edge_running():
        return None  # 端口已就绪（可能上次残留），不重复启动
    args = [
        edge,
        f"--remote-debugging-port={CDP_PORT}",
        "--remote-allow-origins=*",
        f"--user-data-dir={CDP_PROFILE}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-background-timer-throttling",
        "--disable-backgrounding-occluded-windows",
        "--disable-renderer-backgrounding",
        "--disable-sync",
        "--disable-blink-features=AutomationControlled",
        "--headless=new",
        "--disable-gpu",
        "about:blank",
    ]
    try:
        return subprocess.Popen(
            args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
        )
    except Exception:
        return None


def _stop_edge(proc):
    """回收 CDP 浏览器进程（含子进程树）。"""
    if proc is None or proc.poll() is not None:
        return
    try:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                       capture_output=True, timeout=10)
    except Exception:
        pass


def search(platform, keyword, count=20, timeout=600, credentials=None):
    """调用 MediaCrawler 搜索关键词，返回转换后的记录列表。"""
    mc = MC_PLATFORM_MAP.get(platform)
    if not mc:
        raise ValueError(f"MediaCrawler 不支持平台 {platform!r}")
    if not os.path.isdir(config.MEDIACRAWLER_DIR):
        raise RuntimeError(
            f"MediaCrawler 目录不存在：{config.MEDIACRAWLER_DIR}。"
            f"请先 git clone {config.MEDIACRAWLER_REPO}")

    # 凭证：优先显式传入的 Credentials，否则复用扫码登录态
    creds = credentials
    if creds is None:
        from .config import load_credentials
        creds = load_credentials()
    creds = creds.to_dict() if hasattr(creds, "to_dict") else dict(creds or {})
    cookie_str = str(creds.get(COOKIE_FIELD.get(platform, "")) or "")
    if not cookie_str:
        # MC 全平台走 pong() 登录检测，无 Cookie 会进扫码分支在无头浏览器里挂死。
        # 直接快速失败，提示用户先去扫码登录。
        raise RuntimeError(
            f"{platform} 没有登录态 Cookie，MediaCrawler 方式需要登录态。"
            f"请先在 UI 面板对该平台「扫码登录」后再试。")

    out_dir = os.path.join(config.USER_DATA_DIR, "mc_out")
    os.makedirs(out_dir, exist_ok=True)
    out_platform = MC_OUTPUT_DIR.get(platform, mc)
    # 清掉该平台的旧输出，保证 _read_output 读到的是本次结果
    for old in glob.glob(os.path.join(out_dir, out_platform, "**", "search_*.json"),
                         recursive=True):
        try:
            os.remove(old)
        except OSError:
            pass

    # 预启动 CDP 浏览器（MediaCrawler 目录零写入：浏览器 profile 与数据都在其外）
    edge_proc = _start_edge()
    if _edge_running() is False and edge_proc is None:
        raise RuntimeError("无法启动 CDP 浏览器（未找到 msedge.exe），MediaCrawler 方式不可用")
    for _ in range(40):
        if _edge_running():
            break
        time.sleep(0.5)

    env = dict(os.environ)
    env["MULTICRAWL_MC_DIR"] = config.MEDIACRAWLER_DIR
    env["MULTICRAWL_MC_PLATFORM"] = mc
    env["MULTICRAWL_MC_KEYWORD"] = keyword
    env["MULTICRAWL_MC_COUNT"] = str(count)
    env["MULTICRAWL_MC_COOKIES"] = cookie_str
    env["MULTICRAWL_MC_OUTPUT"] = out_dir

    bootstrap = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_mc_run.py")
    try:
        proc = subprocess.run(
            [sys.executable, bootstrap], timeout=timeout,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            env=env)
    except subprocess.TimeoutExpired:
        _stop_edge(edge_proc)
        raise RuntimeError(f"MediaCrawler 超时（{timeout}s）")
    finally:
        _stop_edge(edge_proc)
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "")[-4000:]
        # 依赖缺失（如 xhshow 未装）与登录态无关，不能清凭证——
        # 曾因 ModuleNotFoundError 把刚扫码成功的 xhs cookie 误清。
        if "ModuleNotFoundError" in tail or "ImportError" in tail:
            raise RuntimeError(f"MediaCrawler 依赖缺失（exit {proc.returncode}）：{tail}")
        # 账号风控（无搜索权限）≠ 登录态失效：保留凭证，给出可操作提示
        if platform == "xiaohongshu" and "没有权限访问" in tail:
            raise RuntimeError(
                "小红书账号触发风控（无搜索权限），登录态已保留。"
                "该账号在网页端与接口搜索均被平台限制，建议更换账号或"
                "在 xiaohongshu.com 正常浏览一段时间后再试")
        # 仅当退出信息含明确登录失败信号（pong 未登录→进扫码分支超时/退出）才标记失效
        if any(sig in tail for sig in ("Check login state failed", "login_by_qrcode",
                                       "qrcode", "QRCode", "扫码", "login timeout")):
            from .auth import mark_expired
            mark_expired(platform, f"MediaCrawler 登录失败（exit {proc.returncode}）")
        raise RuntimeError(f"MediaCrawler exited {proc.returncode}: {tail}")

    return _read_output(platform, mc, count, out_dir, out_platform)


def _read_output(platform, mc, count, out_dir=None, out_platform=None):
    # MC 实际输出结构：{base}/{out_platform}/json/search_contents_YYYY-MM-DD.json
    #（store 层的 platform 名与进程参数名不一定一致：weibo 用 weibo、bilibili 用 bili）
    out_platform = out_platform or mc
    if out_dir:
        pattern_dir = os.path.join(out_dir, out_platform)
    else:
        pattern_dir = os.path.join(config.MEDIACRAWLER_DIR, "data", out_platform)
    files = sorted(glob.glob(os.path.join(pattern_dir, "**", "search_*.json"),
                             recursive=True),
                   key=os.path.getmtime, reverse=True)
    if not files:
        raise RuntimeError(f"MediaCrawler 未生成输出：{pattern_dir}/**/search_*.json")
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
