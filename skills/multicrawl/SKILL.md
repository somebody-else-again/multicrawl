---
name: multicrawl
description: 用 Python 调用 multicrawl 库在 B站/知乎/微博/抖音/小红书/快手 统一搜索关键词，得到 18 列结构化记录并可导出 CSV/Excel；含扫码登录态管理、逐平台成败报告、搜索历史与风控/登录失效的错误语义。6 平台统一为一个 search() 函数。
whenToUse: 用户要求搜索/采集/抓取 B站、知乎、微博、抖音、小红书、快手的帖子或视频（按关键词），或要求把多平台搜索结果导出为表格、比较各平台内容、批量检索多个关键词，或提到 multicrawl / 多平台采集 时使用。不适用于读取单个视频/帖子的评论（未实现）或非中文平台。
version: 0.1.0
---

# multicrawl：多平台关键词采集

## 你能做什么

一次调用，6 个平台统一为 **18 列记录**（标题/作者/时间/播放/点赞/评论/…/链接 + 自动推断的内容类型、时长分档、热度等级）。

```python
import multicrawl as mc
recs, report, batch_id = mc.search_report("关键词", 20)   # 6 平台，带逐平台报告
mc.save_records(recs, "out.xlsx")
```

**开始前先读** [PYTHON_API.md](../../../PYTHON_API.md) 的 §3（平台与方式表）、§4（登录态）、§5（错误语义）。本文只给决策规则，API 细节以该文档为准。

## 决策流程

### 1. 先查登录态，再决定搜哪些平台

```python
from multicrawl import auth
st = auth.status()          # {platform: {"ready", "need_login", "state", "detail"}}
ready = [p for p, v in st.items() if v["ready"]]
```

| 平台 | 需要登录？ | 没登录时 |
|---|---|---|
| bilibili | 否 | 直接可搜 |
| zhihu / weibo / douyin / xiaohongshu / kuaishou | 是（扫码一次） | `state="need_login"` → 搜也只会报错 |

- 用户**没要求**登录、也没提登录态 → **只搜 `ready` 的平台**，报告里列出跳过的平台及原因，不要主动弹浏览器。
- 用户**明确要求**采集某未登录平台 → 告知「需要用手机扫码登录一次，会弹出 Edge 窗口」，得到同意后 `auth.login(platform)`（抖音约 5 分钟超时，其他 4 分钟）。登录后立即 `auth.status()` 确认 `ready`。
- `state="expired"` → 凭证已被库清掉，提示用户「上次登录已失效，需重新扫码」，同意后 `auth.login`。

### 2. 选择函数

| 场景 | 用 |
|---|---|
| 多平台、要把失败原因告诉用户 | `search_report(keyword, count, platforms=[...])` → `(records, report, batch_id)` **默认选这个** |
| 只想拿合并结果、不在乎哪个平台失败 | `search_all(keyword, count, platforms=[...])` |
| 单平台、要自定义 `method` / `headless` | `search(platform, keyword, count, **kwargs)` |

`platforms=` **只传 ready 的**（或用户指定的）。默认 6 平台会把未登录平台全试一遍并各报一次错——浪费 1–2 秒且报告很脏。

### 3. count 怎么定

- 默认 20。用户没说数量就用 20。
- `count` 是**每平台**条数，尽力而为；实际可能少于请求（平台返回不足、去重）。
- 每平台翻页有 0.4–1.2 秒间隔：`count=50` 单平台约 5–10 秒，`count=200`（上限）可能 1–2 分钟/平台。**向用户说明耗时预期**，不要一次要 200 又不告知。
- 不要在循环里连续多关键词猛搜同一平台——风控与频率强相关，关键词之间留几秒。

### 4. 处理 report

```python
for p, r in report.items():
    if not r["ok"]:
        ...   # r["error"] 文案决定下一步，见下表
```

| `error` 含 | 凭证 | 你该做 |
|---|---|---|
| `已清除凭证` / `登录态已过期` / `登录态验证失败` | 已清 | 标该平台 `expired`，**问用户是否重新扫码**；不要自动 login |
| `风控` / `已保留` / `签名` / `verify` / `没有权限` / `操作频繁` | 保留 | 不是登录问题。告知用户「平台风控，稍后重试/减少频率」，**不要 logout、不要重新 login**（会清掉有效凭证） |
| `需要登录` / `请扫码` / `Cookie` | — | `need_login`，同第 1 步 |
| `没有登录态 Cookie，MediaCrawler 方式需要登录态` | — | 用户传了 `method="mediacrawler"`；改回默认方式 |
| `未知平台` / `ValueError` | — | 调用错误，检查 `platform` 拼写（`bilibili` 不是 `bili`） |
| 其他（网络、解析） | 不动 | 重试一次；仍失败原样报告 |

**关键区分**：`expired` 是「库已清凭证」，`风控` 是「凭证仍有效」。后者重新登录会丢失好凭证且解决不了问题。

### 5. 输出给用户

- **结果展示**：`records` 是 dict 列表，直接 `save_records(recs, "xxx.csv")`（utf-8-sig，Excel 不乱码）或 `"xxx.xlsx"`。文件名带关键词和日期，放在用户指定目录；没指定用 `mc.default_save_path(keyword, "xlsx")`（落 `~/Documents/multicrawl/`）。
- **不要在对话里贴全表**：>20 条时贴前 10 条（标题 / 平台 / 播放 / 点赞 / 链接）+ 文件路径。`url` 列可直接点开。
- **报告三行**：成功平台及条数 / 失败平台及原因 / 跳过平台（未登录）。
- 用户要「比较各平台」→ 按 `platform` 分组，用 `engagement_level` 或 `play_count` 排序；`content_type` 可看各平台内容形态差异（B站横屏中长视频 vs 抖音/快手竖屏短视频 vs 小红书图文 vs 知乎文章）。

### 6. 回看历史批次

`search_report` 返回 `batch_id`；用户要「上次那个结果再导一份 Excel」→
```python
from multicrawl import history
history.list_history(20)                         # 找 batch_id
history.export_batch(batch_id, ["xlsx"])         # 返回文件路径
```
不要重新搜一遍。

## 硬约束

- **凭证只来自用户扫码**。不要从浏览器配置、其他文件、环境里找 cookie 写进 `~/.multicrawl/credentials.json`；库会主动验证并清掉无效凭证。`Credentials.from_env()` 读 `MULTICRAWL_*_COOKIE` 是给用户自己显式设置的，不是让你去找。
- **不自动登录、不自动退出**。`auth.login` 会弹浏览器窗口、`auth.logout` 会删凭证——都要先问用户。`auth.login` 扫码前会清该平台旧凭证（设计如此，避免旧 token 混入），告知用户。
- **快手默认弹可见窗口**（`headless=False`）因为签名要在真实页面算。后台/服务端场景传 `headless=True`，但成功率会降。
- **评论、单帖详情、定时任务：未实现**。用户要评论 → 明确说做不到，不要用 `mediacrawler` 通道硬凑（它硬编码 `ENABLE_GET_COMMENTS=False`）。
- **`method="mediacrawler"`** 需要本地 MediaCrawler 仓库 + 该平台 cookie；B站永远没 cookie 所以必失败。只在用户明确要求且环境里有仓库时用。
- 平台 id 精确为 `bilibili zhihu weibo douyin xiaohongshu kuaishou`；`"all"` 只在 CLI 的 `platform` 字段有效，Python API 用 `platforms=` 列表。

## 环境与运行

- **Python**：优先用 DSH 自带 `~/.dsh/dsh-runtimes/*/dependencies/python/python.exe`；库目录 `C:\code\multicrawl\src`，依赖目录 `C:\code\multicrawl-deps`（本机约定，通过 `PYTHONPATH` 注入）。用 `run_code` 执行 Python 时设置：
  ```
  PYTHONPATH=C:\code\multicrawl\src;C:\code\multicrawl-deps
  PYTHONIOENCODING=utf-8
  ```
- **自检**：`from multicrawl.cli import check_health; check_health()` → 看 `playwright / curl_cffi / httpx / openpyxl` 是否 `ok`。`playwright_browser` 报 WinError 5 / Lock file 是沙箱 Low IL 问题，不是库坏了——真实登录在插件 UI 里做。
- **沙箱里 login 会失败**（playwright node 被降权）。需要登录时**让用户在 DH 插件面板点「扫码登录」**，或告知用户在自己终端运行 `python -m multicrawl.cli` 输入 `{"command":"login","platform":"zhihu"}`。
- **每个 DSH 请求新起 Python 进程**（CLI 行协议每次一条）；写脚本时一次进程内完成多个步骤，不要一条命令起一次。
- 文档：完整 API 在 `C:\code\multicrawl\PYTHON_API.md`；库/安装说明 `C:\code\multicrawl\README.md`；测试报告 `C:\code\multicrawl\TEST_REPORT.md`。

## 常见错误速查

| 现象 | 原因 | 处理 |
|---|---|---|
| `ModuleNotFoundError: multicrawl` | PYTHONPATH 没加 `src` | 设环境变量 |
| `ImportError: curl_cffi` / `playwright` | 缺 extras | `pip install -e ".[douyin]"` 等；或跳过该平台 |
| 抖音 `verify_check` 且 error 含「已保留」 | 风控 | 不清凭证；等 10–30 分钟或换关键词 |
| 小红书 `apis.xhs_pc_apis` 导入失败 | Spider_XHS 目录不对 | 检查 `SPIDER_XHS_DIR`（默认 `../Spider_XHS`） |
| 快手 `__ks_realm` 超时 | 页面签名对象没就绪 | 库会 reload 重试一次；仍失败检查 Edge 是否被拦 |
| 知乎 `搜索接口返回空数据（登录态可能失效）` | z_c0 过期 | 库已清凭证，重新扫码 |
| 结果数少于 count | 平台返回不足/去重/翻页上限 50 页 | 正常；说明即可 |
