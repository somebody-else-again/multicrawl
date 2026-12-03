# -*- coding: utf-8 -*-
"""多平台内容采集插件（统一接口，通用主题）。

对外统一接口（搜索关键词由调用方自己输入，不写死）：

    from multicrawl import search, search_all, search_report, Credentials

    records = search("bilibili", "你的关键词", 20)   # 无登录平台
    records = search("weibo", "你的关键词", 20)       # 自动复用 ~/.multicrawl 里的扫码登录态
    records = search_all("你的关键词", 20)            # 6 平台
    records, report, batch_id = search_report("你的关键词", 20)  # 带逐平台报告

每条记录为平台无关的 18 列通用结构。
"""
import os

from . import schema
from .infer import enrich
from .config import Credentials, load_credentials, log
from .platforms import REGISTRY

PLATFORMS = sorted(REGISTRY.keys())
COLUMNS = schema.COLUMNS

__all__ = ["search", "search_all", "search_report", "list_platforms", "list_methods",
           "save_records", "default_save_path", "Credentials", "PLATFORMS", "COLUMNS"]


def default_save_path(keyword, ext="csv", ts=None):
    """基于「用户名称 + 搜索内容」生成默认保存路径（Documents/multicrawl 目录下）。

    :param keyword: 搜索关键词（用于文件名）
    :param ext:     csv 或 xlsx
    :param ts:      时间戳（YYYYmmdd_HHMMSS）；None 时用当前时间
    :return: 生成的绝对路径（目录已创建）
    """
    import getpass
    import re
    from datetime import datetime
    user = os.environ.get("USERNAME") or os.environ.get("USER") or getpass.getuser()
    ts = ts or datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_kw = re.sub(r'[\\/:*?"<>|\s]+', "_", str(keyword)).strip("_") or "关键词"
    # 优先 Documents，失败则回退到用户主目录（部分环境 Documents 不可写或受沙箱限制）
    for base in (os.path.join(os.path.expanduser("~"), "Documents"),
                 os.path.expanduser("~")):
        doc_dir = os.path.join(base, "multicrawl")
        try:
            os.makedirs(doc_dir, exist_ok=True)
            return os.path.join(doc_dir, f"{user}_{safe_kw}_{ts}.{ext}")
        except OSError:
            continue
    return os.path.join(".", f"{user}_{safe_kw}_{ts}.{ext}")


def save_records(records, path):
    """把记录列表保存为 CSV（.csv）或 Excel（.xlsx）。

    :return: 写入的文件路径
    """
    path = str(path)
    lower = path.lower()
    # 导出前清一遍孤立 surrogate：search() 路径已在 normalize_record 清过，但调用方
    # 传入自构 dict / 历史批次时可能仍带坏字符，utf-8 编码会直接炸
    ct = schema.clean_text
    rows = [{k: ct(r.get(k, "")) for k in COLUMNS} for r in records]
    if lower.endswith(".csv"):
        import csv
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=COLUMNS)
            writer.writeheader()
            for r in rows:
                writer.writerow(r)
    elif lower.endswith(".xlsx"):
        from openpyxl import Workbook
        from openpyxl.utils import get_column_letter
        wb = Workbook()
        ws = wb.active
        ws.title = "采集数据"
        ws.append(COLUMNS)
        for r in rows:
            ws.append([r.get(k) for k in COLUMNS])
        ws.freeze_panes = "A2"
        for idx, col in enumerate(COLUMNS, start=1):
            ws.column_dimensions[get_column_letter(idx)].width = 14
        wb.save(path)
    else:
        raise ValueError("保存后缀仅支持 .csv 或 .xlsx")
    return path


def list_platforms():
    """返回可用平台 id 列表。"""
    return list(PLATFORMS)


def list_methods(platform=None):
    """返回平台可用方式。

    :param platform: 平台 id；省略则返回 {platform: [方式...]} 全量映射。
    每个方式为 {"id", "name", "tier"}，id 可传给 search(..., method=id)。
    """
    if platform:
        cls = REGISTRY.get(platform)
        if cls is None:
            raise ValueError(f"未知平台 {platform!r}，可用：{PLATFORMS}")
        return list(cls.METHODS)
    return {p: list(c.METHODS) for p, c in REGISTRY.items()}


def search(platform, keyword, count=20, credentials=None, **kwargs):
    """在单个平台搜索关键词，返回统一 18 列记录列表（已去重）。

    :param platform:    平台 id（见 list_platforms()）
    :param keyword:     搜索关键词（由调用方输入）
    :param count:       期望条数（尽力而为，可能少于 count）
    :param credentials: Credentials 对象或 dict；None 时自动复用 ~/.multicrawl 里的扫码登录态
    :return: list[dict]，每条为 18 列结构
    """
    cls = REGISTRY.get(platform)
    if cls is None:
        raise ValueError(f"未知平台 {platform!r}，可用：{PLATFORMS}")
    if credentials is None:
        credentials = load_credentials()
    scraper = cls()
    raw = scraper.search(keyword, count, credentials=credentials, **kwargs)
    out = []
    for rec in raw:
        rec = schema.normalize_record(rec, platform, keyword)
        if rec is None:
            continue
        rec = enrich(rec)
        out.append({k: rec.get(k) for k in schema.COLUMNS})
    return schema.dedup(out)


def search_report(keyword, count=20, platforms=None, credentials=None,
                  method=None, record=True, **kwargs):
    """遍历多平台搜索，返回 (records, report, batch_id)。

    与 search_all 的区别：每个平台的成败都写进 report，失败平台不静默丢弃；
    默认同时写入搜索历史（record=False 时不写历史，仅供 search_all 复用）。

    :param keyword:    搜索关键词（由调用方输入）
    :param platforms:  平台列表；默认全部 6 平台
    :param method:     采集方式；必须是所有目标平台都支持的方式，否则该平台计入失败
    :param record:     是否写入搜索历史（history.jsonl + 批次文件）
    :return: (records, report, batch_id)；report 形如
             {平台: {"ok": bool, "count": int, "error": str}}
    """
    if credentials is None:
        credentials = load_credentials()
    records = []
    report = {}
    for p in platforms or PLATFORMS:
        try:
            recs = search(p, keyword, count, credentials=credentials, method=method, **kwargs)
            report[p] = {"ok": True, "count": len(recs), "error": ""}
            records.extend(recs)
        except Exception as e:  # noqa: BLE001
            report[p] = {"ok": False, "count": 0, "error": str(e)}
            log(f"[{p}] 采集失败: {e}")
    batch_id = None
    if record:
        from . import history
        batch_id = history.record_history(
            keyword, platforms or PLATFORMS, count, method, records, report)
    return records, report, batch_id


def search_all(keyword, count=20, platforms=None, credentials=None, **kwargs):
    """遍历多个平台搜索，合并结果（单个平台失败不中断整体）。

    注意：``method`` 必须是所有目标平台都支持的方式，否则该平台会被跳过并写 stderr
    （唯一 6 平台通用的是 ``mediacrawler``）。单平台失败（如未登录）不中断整体，
    返回结果只包含成功的平台。

    :param keyword:    搜索关键词（由调用方输入）
    :param platforms: 平台列表；默认全部 6 平台
    """
    records, _report, _batch = search_report(
        keyword, count, platforms=platforms, credentials=credentials, record=False, **kwargs)
    return records
