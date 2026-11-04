# -*- coding: utf-8 -*-
"""命令行 JSON 接口（供 Harness 插件 subprocess 调用）。

协议：stdin 每行一个 JSON 请求，stdout 每行一个 JSON 响应。
login 命令会先输出一行 ``{"phase":"waiting_scan",...}``，完成后输出 ``{"phase":"done",...}``。

命令：
  {"command":"list-platforms"}
  {"command":"status"}
  {"command":"login", "platform":"xiaohongshu"}
  {"command":"search", "platform":"bilibili", "keyword":"你的关键词", "count":20}
"""
import json
import sys

from . import config, search, search_all, list_platforms, list_methods, save_records, default_save_path
from .auth import login, status, logout


def emit(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def check_health():
    """检查环境依赖是否就绪（供 UI 显示与诊断）。"""
    out = {"python": sys.version.split()[0]}
    for name in ("playwright", "f2", "httpx", "openpyxl"):
        try:
            __import__(name)
            out[name] = "ok"
        except ImportError:
            out[name] = "missing"
    if out.get("playwright") == "ok":
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                b = p.chromium.launch(channel=config.BROWSER_CHANNEL, headless=True)
                b.close()
            out["playwright_browser"] = "ok"
        except Exception as e:  # noqa: BLE001
            out["playwright_browser"] = "error: " + str(e)[:200]
    return out


def handle(req):
    cmd = req.get("command")
    if cmd == "list-platforms":
        return {"ok": True, "platforms": list_platforms(), "methods": list_methods()}
    if cmd == "health":
        return {"ok": True, "health": check_health()}
    if cmd == "status":
        return {"ok": True, "status": status()}
    if cmd == "logout":
        platform = req.get("platform")
        return {"ok": True, "status": logout(platform)}
    if cmd == "login":
        platform = req.get("platform")
        emit({"ok": True, "phase": "waiting_scan", "platform": platform})
        try:
            login(platform)
            emit({"ok": True, "phase": "done", "status": status()})
        except Exception as e:  # noqa: BLE001
            emit({"ok": False, "phase": "error", "error": str(e)})
        return None
    if cmd == "search":
        platform = req.get("platform")
        keyword = (req.get("keyword") or "").strip()
        if not platform:
            return {"ok": False, "error": "缺少 platform"}
        if not keyword:
            return {"ok": False, "error": "缺少 keyword（搜索关键词由用户输入）"}
        try:
            count = int(req.get("count") or 20)
        except (TypeError, ValueError):
            count = 20
        method = req.get("method")
        if platform == "all":
            records = search_all(keyword, count, method=method)
        else:
            records = search(platform, keyword, count, method=method)
        saved = []
        save_path = (req.get("save_path") or "").strip()
        if save_path:
            saved.append(save_records(records, save_path))
        save_formats = req.get("save_formats")
        if save_formats:
            for ext in save_formats:
                if ext in ("csv", "xlsx"):
                    saved.append(save_records(records, default_save_path(keyword, ext)))
        return {"ok": True, "records": records, "saved": saved if saved else None}
    return {"ok": False, "error": f"未知命令 {cmd!r}"}


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception as e:  # noqa: BLE001
            emit({"ok": False, "error": f"请求不是合法 JSON: {e}"})
            continue
        try:
            resp = handle(req)
        except Exception as e:  # noqa: BLE001
            resp = {"ok": False, "error": str(e)}
        if resp is not None:
            emit(resp)


if __name__ == "__main__":
    main()
