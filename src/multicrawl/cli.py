# -*- coding: utf-8 -*-
"""命令行 JSON 接口（供 Harness 插件 subprocess 调用）。

协议：stdin 每行一个 JSON 请求，stdout 每行一个 JSON 响应。
login 命令会先输出一行 ``{"phase":"waiting_scan",...}``，完成后输出 ``{"phase":"done",...}``。

命令：
  {"command":"list-platforms"}
  {"command":"status"}
  {"command":"login", "platform":"xiaohongshu"}
  {"command":"search", "platform":"bilibili", "keyword":"你的关键词", "count":20}
  {"command":"history", "limit":50}
  {"command":"history-detail", "batch_id":"20261202_133000_ab12"}
  {"command":"delete-history", "batch_id":"20261202_133000_ab12"}
  {"command":"delete-all-history"}
  {"command":"save", "batch_id":"20261202_133000_ab12", "formats":["csv","xlsx"]}
"""
import json
import sys

from . import (config, search, search_report, list_platforms, list_methods,
               save_records, default_save_path)
from .auth import login, status, logout
from .history import list_history, load_batch, export_batch, delete_batch, delete_all_history


def _force_utf8_stdio():
    """CLI 的 JSON 行协议固定 UTF-8。

    Windows 上管道 stdin/stdout 的默认编码是系统 locale（中文系统为 GBK，
    stdin 还会带 surrogateescape）：宿主插件以 UTF-8 写入请求行时，GBK
    解码会产生孤儿 surrogate（如 \\udcaf），随后 json.dumps 编码失败；
    stdout 用 GBK 输出则插件按 UTF-8 读取时乱码。这里显式固定 UTF-8，
    与插件的 Node 端（utf8 解码）对齐，行为不再依赖调用方环境。
    """
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError, OSError):
            pass


_force_utf8_stdio()


def emit(obj):
    try:
        out = json.dumps(obj, ensure_ascii=False)
    except UnicodeEncodeError:
        # 兜底：个别字段含孤立 surrogate（平台接口返回的截断 emoji），编码失败则剔除坏字符
        out = json.dumps(obj, ensure_ascii=True)
    sys.stdout.write(out + "\n")
    sys.stdout.flush()


def check_health():
    """检查环境依赖是否就绪（供 UI 显示与诊断）。"""
    out = {"python": sys.version.split()[0]}
    for name in ("playwright", "curl_cffi", "httpx", "openpyxl"):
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
            raw = req.get("count")
            count = int(raw) if raw not in (None, "") else 20
            if count <= 0:
                count = 20
        except (TypeError, ValueError):
            count = 20
        method = req.get("method")
        if platform == "all":
            records, report, batch_id = search_report(keyword, count, method=method)
            targets = list_platforms()
        else:
            records, report, batch_id = search_report(
                keyword, count, platforms=[platform], method=method)
            targets = [platform]
        saved = []
        save_path = (req.get("save_path") or "").strip()
        if save_path:
            saved.append(save_records(records, save_path))
        save_formats = req.get("save_formats")
        if save_formats:
            for ext in save_formats:
                if ext in ("csv", "xlsx"):
                    saved.append(save_records(records, default_save_path(keyword, ext)))
        return {"ok": True, "records": records, "report": report, "batch_id": batch_id,
                "targets": targets, "saved": saved if saved else None}
    if cmd == "history":
        try:
            limit = int(req.get("limit") or 50)
        except (TypeError, ValueError):
            limit = 50
        return {"ok": True, "history": list_history(limit)}
    if cmd == "history-detail":
        batch = load_batch(req.get("batch_id") or "")
        if batch is None:
            return {"ok": False, "error": "找不到该批次（或批次文件已损坏）"}
        return {"ok": True, "batch": batch}
    if cmd == "delete-history":
        bid = req.get("batch_id") or ""
        if not bid:
            return {"ok": False, "error": "缺少 batch_id"}
        removed = delete_batch(bid)
        if not removed:
            return {"ok": False, "error": "找不到该批次（或批次 id 非法）"}
        return {"ok": True, "deleted": bid,
                "note": "仅删除历史记录与批次缓存；已导出的 csv/xlsx 文件保留"}
    if cmd == "delete-all-history":
        removed = delete_all_history()
        if not removed:
            return {"ok": True, "deleted": 0, "note": "本来就没有历史记录"}
        return {"ok": True, "deleted": removed,
                "note": f"已删除 {removed} 条历史记录与批次缓存；已导出的 csv/xlsx 文件保留"}
    if cmd == "save":
        formats = req.get("formats") or ["csv"]
        try:
            paths = export_batch(req.get("batch_id") or "", formats)
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        return {"ok": True, "saved": paths}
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
