# multicrawl 安装与使用教程

面向新用户的完整上手教程：安装 Python 库 → 安装 DSH 插件 → 扫码登录 → 搜索采集 → 导出数据。
全程不需要手动复制 cookie。

---

## 一、它是什么

`multicrawl` 有两个组成部分：

| 部分 | 仓库 | 作用 |
|---|---|---|
| Python 库 | https://github.com/somebody-else-again/multicrawl | 真正干活的采集核心：6 平台统一搜索、登录态管理、18 列输出、CSV/Excel 导出 |
| DSH 插件 | https://github.com/somebody-else-again/multicrawl-plugin | 在 DeepSeek Harness 侧边栏提供可视化面板 + 给 Agent 用的 `multicrawl_search` 工具 |

支持平台：**B站 / 知乎 / 微博 / 抖音 / 小红书 / 快手**。关键词任意输入，不写死主题。

---

## 二、安装 Python 库

### 1. 环境要求

- Python 3.9+
- Windows / macOS / Linux 均可（扫码登录需要本机 Chrome 或 Edge）
- 装完库后，B站 / 知乎 / 微博即可直接用；其他平台按下表补依赖

### 2. 安装库本体

克隆仓库后从源码安装（推荐）：

```bash
git clone https://github.com/somebody-else-again/multicrawl.git
cd multicrawl
pip install -e ".[all]"
```

`[all]` 会一次性装齐 curl_cffi、playwright、httpx、openpyxl 等全部 pip 依赖。
只想装最小集合就按平台选：

```bash
pip install -e ".[douyin]"       # 抖音：curl_cffi
pip install -e ".[kuaishou]"     # 快手：playwright + httpx
pip install -e ".[login]"        # 扫码登录：playwright
pip install -e ".[excel]"        # Excel 导出：openpyxl
```

> 也可以先只装库 `pip install -e .`，后面用哪个平台再补哪个依赖。
> B站 / 知乎 / 微博零额外依赖。

### 3. 两个非 pip 依赖（只在用到时安装）

- **小红书**：签名库不是 pip 包，需要从 GitHub 克隆到项目同级目录：

  ```bash
  git clone https://github.com/cv-cat/Spider_XHS.git
  ```

  并确保本机有 `node`（Windows 上 DSH 自带 node 也能被自动发现）。
  可用环境变量 `SPIDER_XHS_DIR` 指定它的位置。

- **MediaCrawler 候选项**（可选，一般不用）：`git clone https://github.com/NanmiCoder/MediaCrawler`，
  用环境变量 `MEDIACRAWLER_DIR` 指定位置。当前它的无头登录流程有问题，建议只用各平台默认方式。

### 4. 验证安装

```bash
python -m multicrawl.cli <<< '{"command":"health"}'
```

返回里 `python / curl_cffi / httpx / openpyxl / playwright / playwright_browser` 各项应为 `"ok"`。
（`playwright_browser` 检测会真的无头启动一次浏览器来探测。）

---

## 三、安装 DSH 插件

插件提供两种用法：**侧边栏可视化面板**（适合点鼠标）和 **Agent 工具 `multicrawl_search`**（适合对话里让 AI 采集）。两者共用同一份登录态。

### 1. 安装

在 DeepSeek Harness 中安装 bundle（插件目录里有 `cordis.patch.yml` 声明）：

```bash
# 克隆插件仓库
git clone https://github.com/somebody-else-again/multicrawl-plugin.git
cd multicrawl-plugin
```

在 DSH 里通过插件管理界面加载该目录（bundle id 为 `multicrawl`）。加载后侧边栏出现「多平台采集」图标，同时 Agent 获得 `multicrawl_search` 工具。

### 2. 配置（仅特殊环境需要）

默认插件会自动找到已安装的 `multicrawl` 库。若你的 Python 环境特殊，可在 `cordis.patch.yml` 中显式指定：

```yaml
- insert:
    - id: multicrawl
      name: '@local/multicrawl'
      config:
        python: python                 # Python 可执行文件（留空自动探测）
        libDir: /path/to/multicrawl/src # 本地源码目录（可选）
        depsDir: ''                    # site-packages 不可写时的额外依赖目录
        tmpDir: ''                     # 系统 TEMP 不可写时的浏览器临时目录
        graceMs: 300000                # 子进程超时（扫码等待，默认 5 分钟）
```

探测顺序：`config.python` → 环境变量 `MULTICRAWL_PYTHON` → DSH 自带 Python → PATH 里的 `python`。

### 3. 插件实测接口

插件后端 HTTP 路由为 `POST /multicrawl-api`，body 形如 `{"command": "...", ...}`：

```json
{"command": "list-platforms"}
{"command": "health"}
{"command": "status"}
{"command": "login", "platform": "zhihu"}
{"command": "search", "keyword": "AI", "platform": "all", "count": 20}
{"command": "history", "limit": 20}
```

面板里的按钮已经封装好这些调用，普通用户不用手写请求。

---

## 四、扫码登录

需要登录的平台：**知乎、微博、抖音、小红书、快手**。B站无需登录。

- 面板上：点对应平台的「扫码登录」按钮 → 弹出 Edge 浏览器 → 手机扫码 → 自动关闭并保存登录态。
- Python 里：

  ```python
  from multicrawl import auth
  auth.login("zhihu")   # 弹浏览器扫码
  auth.status()         # 查看状态：ready / expired / need_login
  ```

登录态保存在 `~/.multicrawl/credentials.json`（抖音、快手另有持久浏览器 profile 目录）。
删除该目录即可清除全部登录态。

**注意**：

- 登录过期时库会清空该平台凭证并标记 `expired`，面板显示「登录过期」，点「重新登录」即可。
- 平台风控（抖音 `verify_check`、小红书「没有权限」等）**不会**清凭证，稍后重试即可，不要反复扫码。
- 扫码前请让浏览器窗口保持在前台；扫码失败不会破坏已有凭证。

---

## 五、搜索采集

### 方式一：面板 / 对话

- 面板：输入关键词 → 选平台（默认全部）→ 点「开始采集」→ 看表格结果和逐平台报告。
- 对话：直接对 Agent 说「用 multicrawl 搜索知乎上关于 AI 的内容，20 条」，Agent 会调用 `multicrawl_search`。

### 方式二：Python 代码

```python
import multicrawl as mc

# 单平台
rows = mc.search("bilibili", "人工智能", 10)

# 多平台 + 逐平台报告（推荐）
recs, report, batch_id = mc.search_report("AI", 20)
print(report)  # {'bilibili': {'ok': True, 'count': 20, 'error': ''}, ...}

# 导出
mc.save_records(recs, "result.xlsx")
```

`count` 是尽力而为，实际可能少于请求数。每平台翻页有间隔（0.4–1.2 秒），不要高频批量请求。

### 18 列输出

`platform, title, author, publish_time, content_type, duration_bucket, engagement_level,
play_count, like_count, comment_count, share_count, coin_count, favorite_count,
danmaku_count, duration_sec, data_source, keyword, url`

平台不提供的指标为 `None`（如抖音/小红书搜索接口无播放量、快手搜索无评论数）。
完整字段说明见仓库里的 `PYTHON_API.md`。

### 搜索历史

每次 `search_report` 自动存档到 `~/.multicrawl/history/`，可事后回看和补导出：

```python
from multicrawl import history
history.list_history(limit=20)
history.export_batch(batch_id, ["csv", "xlsx"])
```

面板上也有「历史搜索」按钮，点批次即可补导出。

---

## 六、常见问题

| 现象 | 原因 / 处理 |
|---|---|
| `health` 里某项 `missing` | `pip install -e ".[all]"` 重装依赖 |
| 小红书报找不到 Spider_XHS | 克隆到项目同级目录或设置 `SPIDER_XHS_DIR` |
| 快手采集弹出浏览器窗口 | 默认 `headless=False`；服务端调用传 `headless=True` |
| 抖音报「风控…已保留」 | 不是登录失效，稍后重试；不要重新扫码 |
| 某平台显示「登录过期」 | 点「重新登录」扫码 |
| `play_count` / `comment_count` 为 None | 平台搜索接口本身不返回该指标，非 bug |
| 插件面板提示 Python 找不到 | 设置 `MULTICRAWL_PYTHON` 环境变量或在 `cordis.patch.yml` 里写 `python` |

---

## 七、合规声明

仅用于个人学习研究，采集平台公开聚合数据，请求已限流。
请遵守各平台服务条款，不要高频批量采集或用于商业用途。
