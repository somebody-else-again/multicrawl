# multicrawl

通用多平台内容采集库：在 **B站 / 知乎 / 微博 / 抖音 / 小红书 / 快手** 按**任意关键词**搜索内容，
返回统一的 18 列结构，支持**浏览器扫码登录**（无需手动复制 cookie），并可一键导出 **CSV / Excel**。

主题无关 —— 搜「AI」「美食」「旅行」或任何你想研究的话题都可以。

> **用 Python 代码调用本库？** 读 [PYTHON_API.md](PYTHON_API.md)（完整 API、平台/方式表、登录态管理、错误语义、环境变量）。
> **让 DSH Agent 调用？** 已附带 skill：[skills/multicrawl/SKILL.md](skills/multicrawl/SKILL.md)，复制到 `~/.dsh/skills/multicrawl/` 即可被加载。

## 特性

- **6 平台统一接口**：`search(platform, keyword, count)`，关键词由你输入，不写死
- **每平台多方式可选**：主方式 + MediaCrawler 候选项（见下方方式总览）
- **浏览器扫码登录**：弹出浏览器用手机扫码，登录态自动保存到 `~/.multicrawl/`
- **18 列统一输出**：平台、标题、作者、内容形式、时长档、热度档、播放/点赞/评论/转发等
- **一键保存 CSV / Excel**：`save_records()` 导出 `.csv` 或 `.xlsx`
- **逐平台采集报告**：`search_report()` 返回每平台成功/失败明细，不再静默吞掉失败
- **搜索历史 + 事后导出**：每次搜索自动存档，之后随时回看并补导出 CSV / Excel
- **环境自检**：`health` 命令报告 Python / playwright / curl_cffi / httpx 依赖是否就绪
- **零依赖起步**：B站 / 知乎 / 微博 只用 Python 标准库，开箱即用

## 各平台方式总览

每个平台有「主方式」和「MediaCrawler 候选项」两种可选（`method` 参数切换）。

| 平台 | 主方式 | 档位 | 候选项 |
|---|---|---|---|
| B站 | `api` 公开API | 1 · 纯HTTP | `mediacrawler` |
| 知乎 | `api` Cookie+搜索接口 | 1 · 纯HTTP | `mediacrawler` |
| 微博 | `api` Cookie+主站接口 | 1 · 纯HTTP | `mediacrawler` |
| 抖音 | `direct` 直连搜索接口 | 1 · 纯HTTP | `mediacrawler` |
| 小红书 | `xhs` Spider_XHS签名 | 2 · 本地签名 | `mediacrawler` |
| 快手 | `direct` 页面算签名直连 | 3 · 页面签名+直连 | `mediacrawler` |

> 不使用「浏览器交互 + 监听接口」方案（易触发风控）。

## 快速开始

### 1. 获取代码

```bash
git clone https://github.com/<你的用户名>/multicrawl.git
cd multicrawl
```

> 没有git:
> 进入仓库首页，右侧点击 “Releases”
> 在 Releases 列表中选择你要下载的版本
> 点击下载 ".whl" 文件
> 然后运行
> ```bash
> pip install .\multicrawl-0.1.0-py3-none-any.whl   # 换成你下载的 .whl 文件的实际路径
> ```

### 2. 安装依赖（按需）

| 平台 | pip 依赖 | 说明 |
|---|---|---|
| B站 / 知乎 / 微博 | 无 | Python 标准库，开箱即用 |
| 抖音 | `curl_cffi` | 直连搜索接口（跳过签名） |
| 快手 | `playwright` + `httpx` | 浏览器用本机 Edge |
| 小红书 | Spider_XHS 的 pip 依赖（见 `requirements.txt`）+ node | 签名库需 git clone，见下方 |
| 导出 Excel | `openpyxl` | `.csv` / `.xlsx` 保存 |

一键安装全部 pip 依赖（不含 Spider_XHS / MediaCrawler 两个 git 仓库），任选其一：

```bash
pip install -e ".[all]"            # 从源码安装并装全部依赖（推荐）
pip install -r requirements.txt    # 只装依赖
```

小红书签名库 Spider_XHS（从 GitHub 克隆到项目同级目录）：

```bash
git clone https://github.com/cv-cat/Spider_XHS.git
```

> 也可用环境变量 `SPIDER_XHS_DIR` 指定 Spider_XHS 所在目录。

**MediaCrawler 候选项**（每个平台都有，作为主方式的备选）：

```bash
git clone https://github.com/NanmiCoder/MediaCrawler.git
cd MediaCrawler && pip install -r requirements.txt
```

> 也可用环境变量 `MEDIACRAWLER_DIR` 指定 MediaCrawler 目录。

**若目标 Python 的 site-packages 不可写**（受管环境 / 沙箱），可把依赖装到自定义目录再引入：

```bash
pip install --target /path/to/multicrawl-deps -r requirements.txt
export PYTHONPATH=/path/to/multicrawl-deps:$PYTHONPATH     # Windows: set PYTHONPATH=...
```

Harness 插件也可在 `cordis.patch.yml` 里用 `depsDir` 指该目录。

### 3. 使用

```python
from multicrawl import search, search_all, save_records, list_methods, Credentials

# 无登录平台（B站）直接搜
records = search("bilibili", "AI", 20)

# 需要登录的平台：先扫码登录一次（弹出浏览器，手机扫码）
from multicrawl.auth import login
login("weibo")
login("zhihu")
login("douyin")
login("xiaohongshu")
login("kuaishou")

# 之后自动复用登录态
records = search("weibo", "美食", 20)
records = search_all("旅行", 20)          # 6 平台一起搜（未登录平台会被跳过，见下方说明）

# 逐平台采集报告 + 自动写历史（推荐；返回 结果, 报告, 批次号）
records, report, batch_id = search_report("AI", 20)
print(report)   # {"bilibili": {"ok": true, "count": 5}, "douyin": {"ok": false, "error": "..."}}

# 历史：回看最近批次、读某批全量结果、事后导出
from multicrawl.history import list_history, load_batch, export_batch
list_history(10)                          # 最近的搜索批次（摘要）
batch = load_batch(batch_id)              # 某批的完整记录
export_batch(batch_id, ["csv", "xlsx"])   # 搜索时没保存？事后补导出

# 每个平台有多种方式可选
list_methods("bilibili")                  # [{"id":"api",...},{"id":"mediacrawler",...}]
records = search("bilibili", "AI", 20, method="mediacrawler")

# 保存为 CSV 或 Excel
save_records(records, "result.csv")
save_records(records, "result.xlsx")
```

## 运行测试

```bash
pip install pytest          # 或 pip install -e ".[test]"；本机已装可跳过
python -m pytest tests -q   # 155 项：schema / 去重 / 推断 / 报告 / 历史 / 六平台登录态与风控分流 / CLI / MediaCrawler 离线
```

测试全程不联网、不触碰真实登录态：凭证与历史都会重定向到临时目录，
`search` 的平台实现被替身替换，可离线快速回归。

> `search_all` 对单个平台失败（如未登录、或 `method` 在该平台不可用）不中断整体，
> 失败原因写 stderr，返回结果只包含成功的平台。想拿到全平台结果请先 `login()` 每个平台；
> 跨平台传 `method` 时，唯一 6 平台通用的是 `mediacrawler`。

## Python API

| 函数 | 说明 |
|---|---|
| `search(platform, keyword, count=20, method=None, credentials=None)` | 单平台搜索，返回 18 列记录列表（已按 url 去重） |
| `search_all(keyword, count=20, platforms=None)` | 多平台搜索（默认 6 平台），单平台失败不中断 |
| `search_report(keyword, count=20, platforms=None, method=None, record=True)` | 返回 `(records, report, batch_id)`；默认写入搜索历史 |
| `list_platforms()` | 返回可用平台 id 列表 |
| `list_methods(platform=None)` | 返回平台可用方式（id / 名称 / 档位） |
| `save_records(records, path)` | 保存为 `.csv` 或 `.xlsx` |
| `login(platform)` | 浏览器扫码登录 |
| `Credentials` | 凭证对象（也可用环境变量 `MULTICRAWL_*` 提供） |

搜索历史（`multicrawl.history`）：

| 函数 | 说明 |
|---|---|
| `record_history(keyword, platform, count, method, records, report, saved=None)` | 写入一个批次（返回 batch_id） |
| `list_history(limit=50)` | 最近批次摘要，最新在前 |
| `load_batch(batch_id)` | 读取某批全量记录（含 report） |
| `export_batch(batch_id, formats)` | 事后导出某批为 csv / xlsx |

## 命令行（JSON 协议）

```bash
echo '{"command":"list-platforms"}' | python -m multicrawl.cli
echo '{"command":"search","platform":"bilibili","keyword":"AI","count":20}' | python -m multicrawl.cli
echo '{"command":"search","platform":"all","keyword":"AI","count":20,"save_path":"result.csv"}' | python -m multicrawl.cli
echo '{"command":"history","limit":10}' | python -m multicrawl.cli
echo '{"command":"history-detail","batch_id":"20261202_131001_1ca1"}' | python -m multicrawl.cli
echo '{"command":"save","batch_id":"20261202_131001_1ca1","formats":["csv","xlsx"]}' | python -m multicrawl.cli
echo '{"command":"health"}' | python -m multicrawl.cli
```

命令：`list-platforms` / `status` / `login` / `search` / `history` / `history-detail` / `save` / `health`
（stdin 每行一个 JSON 请求，stdout 每行一个 JSON 响应）。

`search` 参数：

| 参数 | 说明 |
|---|---|
| `platform` | 平台 id，或 `all`（6 平台一起搜） |
| `keyword` | 搜索关键词（必填，由你输入） |
| `count` | 期望条数（默认 20） |
| `method` | 方式 id（见方式总览；省略用主方式） |
| `save_path` | 保存路径，`.csv` / `.xlsx`（省略则不保存） |

`search` 响应还带 `report`（逐平台成功/失败明细）、`batch_id`（本次搜索的批次号）、`targets`（实际搜索的平台列表）。
`save` 用于事后导出某批：`batch_id` + `formats`（`["csv","xlsx"]`）。

## 输出字段（18 列，主题无关）

`platform` / `title` / `author` / `publish_time` / `content_type` / `duration_bucket` / `engagement_level` /
`play_count` / `like_count` / `comment_count` / `share_count` / `coin_count` / `favorite_count` / `danmaku_count` /
`duration_sec` / `data_source` / `keyword` / `url`

## 登录态存储

扫码登录后的凭证保存在 `~/.multicrawl/`（`credentials.json` + `browser_profile/`），删除该目录即可清除登录态。

### 登录态过期会自动清理

采集时若平台明确返回「登录态失效」（抖音空数据/风控、小红书无权限、快手 `result != 1` 等），库会：

1. 立即清空该平台的 cookie / token；
2. 在 `credentials.json` 的 `expired` 字段记下失效原因；
3. 抛出明确错误提示重新扫码。

`status()` 因此有三种状态，UI 据此显示：

| `state` | 含义 | UI 显示 |
|---|---|---|
| `ready` | 凭证齐全 | ·已登录（绿点） |
| `expired` | 登录过但已失效，凭证已清除 | ·登录过期（橙点）+「重新登录」 |
| `need_login` | 从未登录 | ·未登录（灰点）+「扫码登录」 |

重新扫码登录成功后，`expired` 标记会自动移除。

## 合规

仅用于个人学习研究，采集平台公开聚合数据，请求已限流。请遵守各平台服务条款，勿高频批量采集。
