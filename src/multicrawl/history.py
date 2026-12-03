# -*- coding: utf-8 -*-
"""搜索历史与批次存储（数据管理）。

每次搜索生成一个批次：

- 批次文件：``<USER_DATA_DIR>/history/batches/<batch_id>.json``（含全量 records 与 report）
- 索引行：``<USER_DATA_DIR>/history.jsonl``（每批一行摘要，倒序读取）

用途：回看历史、事后导出（搜索时没勾保存格式，之后仍可导出）。
"""
import json
import os
import time
import uuid

from . import config
from . import save_records


def _index_file():
    return os.path.join(config.USER_DATA_DIR, "history.jsonl")


def _batches_dir():
    return os.path.join(config.USER_DATA_DIR, "history", "batches")


def _ensure_dirs():
    os.makedirs(_batches_dir(), exist_ok=True)


def _new_batch_id():
    return time.strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:4]


def record_history(keyword, platform, count, method, records, report, saved=None):
    """把一次搜索写入历史，返回 batch_id。

    :param records: 本次搜索的记录列表（18 列）
    :param report:  per-platform 报告 dict（{平台: {ok, count, error}}）
    :param saved:   已导出的文件路径列表
    """
    _ensure_dirs()
    batch_id = _new_batch_id()
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    total = len(records)
    ok_platforms = sum(1 for r in (report or {}).values() if r.get("ok"))
    batch_file = os.path.join(_batches_dir(), batch_id + ".json")
    batch = {
        "batch_id": batch_id,
        "time": ts,
        "keyword": keyword,
        "platform": platform,
        "count": count,
        "method": method,
        "total": total,
        "report": report or {},
        "saved": saved or [],
        "records": records,
    }
    try:
        with open(batch_file, "w", encoding="utf-8") as f:
            try:
                json.dump(batch, f, ensure_ascii=False)
            except UnicodeEncodeError:
                # 个别字段含孤立 surrogate（如管道 stdin 解码错位），退回 ASCII 转义
                f.seek(0)
                f.truncate()
                # ensure_ascii=True 也会对 surrogate 报错（Python 3.12：surrogates not allowed），
                # 先把记录里的坏字符串清掉再落盘
                from .schema import clean_text
                batch["records"] = [
                    {k: clean_text(v) for k, v in r.items()} for r in batch.get("records", [])
                ]
                json.dump(batch, f, ensure_ascii=True)
    except OSError as e:
        config.log(f"[history] 批次文件写入失败（历史索引仍会记录）: {e}")
        batch_file = ""
    line = {
        "batch_id": batch_id,
        "time": ts,
        "keyword": keyword,
        "platform": platform,
        "count": count,
        "method": method,
        "total": total,
        "ok_platforms": ok_platforms,
        "batch_file": batch_file,
        "saved": saved or [],
    }
    try:
        with open(_index_file(), "a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
    except OSError as e:
        config.log(f"[history] 历史索引写入失败: {e}")
    return batch_id


def list_history(limit=50):
    """返回最近的历史条目（倒序，最新在前）。无历史文件时返回空列表。"""
    if not os.path.exists(_index_file()):
        return []
    lines = []
    try:
        with open(_index_file(), encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        lines.append(json.loads(line))
                    except ValueError:
                        continue
    except OSError as e:
        config.log(f"[history] 历史索引读取失败: {e}")
        return []
    return list(reversed(lines[-limit:]))


def load_batch(batch_id):
    """加载一个批次（含 records）。不存在或损坏返回 None。"""
    if not batch_id or any(c in batch_id for c in "/\\:.") or ".." in batch_id:
        return None  # 防路径穿越（含盘符冒号、任意点号）
    batch_file = os.path.join(_batches_dir(), batch_id + ".json")
    if not os.path.exists(batch_file):
        return None
    try:
        with open(batch_file, encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:  # noqa: BLE001
        config.log(f"[history] 批次读取失败 {batch_id}: {e}")
        return None


def delete_batch(batch_id):
    """删除一个历史批次：批次文件 + 索引行；**不触碰已导出的 CSV/XLSX 文件**。

    导出的文件由 ``saved`` 字段记录，可能位于用户任意目录，删除历史只应
    移除 UI 上的记录与本地批次缓存，不应连带删掉用户的成果文件。

    :return: True 表示至少删到了批次文件或索引行；False 表示 id 非法或不存在。
    """
    if not batch_id or any(c in batch_id for c in "/\\:.") or ".." in batch_id:
        return False  # 防路径穿越（与 load_batch 同一校验）
    removed = False

    # 1. 批次文件
    batch_file = os.path.join(_batches_dir(), batch_id + ".json")
    try:
        if os.path.exists(batch_file):
            os.remove(batch_file)
            removed = True
    except OSError as e:
        config.log(f"[history] 批次文件删除失败 {batch_id}: {e}")

    # 2. 索引行（逐行过滤，损坏行原样保留，避免误伤其它记录）
    idx = _index_file()
    if os.path.exists(idx):
        try:
            with open(idx, encoding="utf-8") as f:
                raw_lines = f.readlines()
            kept = []
            for line in raw_lines:
                stripped = line.strip()
                if stripped:
                    try:
                        obj = json.loads(stripped)
                        if isinstance(obj, dict) and obj.get("batch_id") == batch_id:
                            removed = True
                            continue
                    except ValueError:
                        pass
                kept.append(line)
            if removed:
                # 先写临时文件再原子替换，避免中途失败破坏整个索引
                tmp = idx + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    f.writelines(kept)
                os.replace(tmp, idx)
        except OSError as e:
            config.log(f"[history] 历史索引删除失败 {batch_id}: {e}")

    return removed


def delete_all_history():
    """删除全部历史记录：所有批次文件 + 索引行。

    与 ``delete_batch`` 同样**不触碰已导出的 CSV/XLSX 文件**（它们可能位于
    用户任意目录，不在历史数据范围内）。

    :return: 删除的批次数（0 表示本来就没有历史）。
    """
    entries = list_history(limit=10 ** 9)  # 取全部（list_history 内部倒序取末 limit）
    deleted = 0
    for e in entries:
        bid = e.get("batch_id") if isinstance(e, dict) else None
        if bid and delete_batch(bid):
            deleted += 1
    return deleted


def export_batch(batch_id, formats):
    """事后导出某批结果；formats 为 'csv'/'xlsx' 列表。

    :return: 写入的文件路径列表
    """
    batch = load_batch(batch_id)
    if batch is None:
        raise ValueError(f"找不到批次 {batch_id!r}")
    records = batch.get("records") or []
    if not records:
        raise ValueError(f"批次 {batch_id} 没有可导出的记录")
    from . import default_save_path
    keyword = batch.get("keyword") or "关键词"
    bad = [e for e in (formats or ()) if e not in ("csv", "xlsx")]
    if bad:
        raise ValueError(f"不支持的导出格式 {bad!r}，可选 'csv' / 'xlsx'")
    # 文件名复用批次时间戳，便于与历史对照
    ts = None
    try:
        ts = time.strftime("%Y%m%d_%H%M%S",
                           time.strptime(batch.get("time") or "", "%Y-%m-%d %H:%M:%S"))
    except ValueError:
        ts = None
    paths = []
    for ext in formats or ("csv",):
        paths.append(save_records(records, default_save_path(keyword, ext, ts=ts)))
    return paths
